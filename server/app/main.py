"""FastAPI app: sessions, answers, revisions, SSE, exports (Phases 4-6)."""
from __future__ import annotations

# ruff: noqa: E402
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Literal

_SERVER_DIR = str(Path(__file__).resolve().parents[1])
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import (
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import winloop  # noqa: F401  (must run before asyncio/psycopg on Windows)
from app.api_sse import sse_response
from app.exports import to_markdown, to_openapi_yaml
from app.gateway.base import Gateway, GatewayError, GatewayRateLimited, ScopedGateway
from app.gateway.config import load_models_config
from app.gateway.litellm_gateway import LiteLLMGateway
from app.mcp_server import build_mcp_app, mcp, set_inprocess_app
from app.observability import REQUESTS, SESSIONS_CREATED, get_logger, setup_logging, trace_id_var
from app.optimizer.router import build_proxy_router
from app.pipeline.orchestrator import (
    PipelineContext,
    cancel_session,
    run_pipeline_job,
    run_revision_job,
)
from app.pipeline.states import InvalidTransition
from app.security import (
    SlidingWindowRateLimiter,
    enforce_daily_spend,
    redact_secrets,
    require_bearer,
    resolve_byok_context,
)
from app.settings import Settings, get_settings
from app.speech.lint import lint_transcript, transcript_problem
from app.speech.readiness import calculate_readiness_score
from app.storage.db import close_pool, open_pool
from app.storage.migrate import apply_migrations
from app.storage.repos import EventsRepo, JobsRepo, QuestionsRepo, SessionsRepo, VersionsRepo
from app.ui_api import build_ui_router


class CreateSession(BaseModel):
    idea: str = Field(min_length=1)
    input_type: Literal["idea", "transcript"] = "idea"
    single_round_questions: bool = False


class SpeechLintIn(BaseModel):
    transcript: str = Field(min_length=1)


class AnswerItem(BaseModel):
    id: str
    answer: str = Field(min_length=1)


class AnswersIn(BaseModel):
    answers: list[AnswerItem] = Field(default_factory=list)
    use_defaults: bool = False
    skip_remaining: bool = False


class RevisionIn(BaseModel):
    type: str = Field(pattern=r"^(change_request|failure_report)$")
    feedback: str = Field(min_length=1)


def build_gateway(settings: Settings) -> Gateway:
    cfg = load_models_config(settings.models_config, settings.active_config)
    return LiteLLMGateway(cfg)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.settings = settings
    app.state.rate_limiter = SlidingWindowRateLimiter(
        getattr(settings, "rate_limit_per_min", 30)
    )
    app.state.ephemeral_keys = {}
    setup_logging(settings.log_level)
    if settings.run_migrations_on_startup:
        apply_migrations(settings.database_url)
    app.state.pool = await open_pool(settings.database_url)
    app.state.gateway = build_gateway(settings)
    set_inprocess_app(app)
    async with mcp.session_manager.run():
        yield
    await close_pool()


def create_app(gateway: Gateway | None = None) -> FastAPI:
    app = FastAPI(title="OptiSpec", lifespan=lifespan)
    if gateway is not None:  # test injection: skip real gateway construction
        original = app.router.lifespan_context

        @asynccontextmanager
        async def patched(app: FastAPI) -> AsyncIterator[None]:
            async with original(app):
                app.state.gateway = gateway
                yield

        app.router.lifespan_context = patched

    def ctx(
        request: Request,
        *,
        api_key: str | None = None,
        model_override: str | None = None,
    ) -> PipelineContext:
        settings: Settings = request.app.state.settings
        gw = request.app.state.gateway
        if api_key is not None or model_override is not None:
            gw = ScopedGateway(gw, api_key=api_key, model_override=model_override)
        return PipelineContext(
            request.app.state.pool, gw, settings.max_questions_per_round
        )

    def repos(request: Request) -> dict:
        pool = request.app.state.pool
        return {
            "sessions": SessionsRepo(pool),
            "jobs": JobsRepo(pool),
            "questions": QuestionsRepo(pool),
            "events": EventsRepo(pool),
        }

    @app.middleware("http")
    async def trace_and_metrics(request: Request, call_next):  # type: ignore[no-untyped-def]
        import uuid as _uuid

        tid = request.headers.get("X-Trace-Id") or _uuid.uuid4().hex
        token = trace_id_var.set(tid)
        try:
            response = await call_next(request)
        finally:
            trace_id_var.reset(token)
        REQUESTS.labels(request.method, request.url.path, str(response.status_code)).inc()
        response.headers["X-Trace-Id"] = tid
        if request.url.path in ("/ui", "/ui/", "/ui/index.html"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/metrics")
    async def metrics() -> Response:
        from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/healthz", response_class=PlainTextResponse)
    async def healthz(request: Request) -> PlainTextResponse:
        pool = getattr(request.app.state, "pool", None)
        if pool is not None:
            try:
                async with pool.connection() as conn:
                    async with conn.cursor() as cur:
                        await cur.execute("SELECT 1")
            except Exception as exc:
                get_logger("api").warning(
                    "healthz_db_error",
                    exc_type=type(exc).__name__,
                    error=redact_secrets(str(exc))[:200],
                )
                return PlainTextResponse("DB unreachable", status_code=503)
        return PlainTextResponse("OK")

    @app.post("/speech/lint")
    async def speech_lint(
        body: SpeechLintIn,
        request: Request,
        _auth: None = Depends(require_bearer),
    ) -> JSONResponse:
        problem = transcript_problem(body.transcript)
        if problem is not None:
            raise HTTPException(422, problem)
        api_key, model_override, tenant_id = resolve_byok_context(request, route_kind="app")
        settings: Settings = request.app.state.settings
        request.app.state.rate_limiter.check(
            request.client.host if request.client else "anon"
        )
        sessions = repos(request)["sessions"]
        await enforce_daily_spend(sessions, settings.spend_cap_usd_per_day, tenant_id=tenant_id)
        gw = ScopedGateway(
            request.app.state.gateway, api_key=api_key, model_override=model_override
        )
        try:
            lint, res = lint_transcript(gw, body.transcript)
        except GatewayRateLimited as exc:
            raise HTTPException(429, redact_secrets(str(exc))) from exc
        except GatewayError as exc:
            from app.security import friendly_upstream_error

            raise HTTPException(502, friendly_upstream_error(exc)) from exc
        await sessions.add_daily_spend(res.cost_usd or 0.0, tenant_id=tenant_id)
        get_logger("api").info(
            "speech_lint_completed",
            length=len(body.transcript),
            model=res.model,
            contradictions=len(lint.contradictions),
            missing_decisions=len(lint.missing_decisions),
            questions=len(lint.questions),
        )
        score = calculate_readiness_score(lint.contradictions, lint.missing_decisions)
        return JSONResponse({
            "lint": lint.model_dump(),
            "readiness": {"baseline": score.baseline, "current": score.current},
            "usage": res.usage.model_dump(),
            "model": res.model,
            "latency_ms": res.latency_ms,
            "cost_usd": res.cost_usd,
        })

    @app.post("/sessions", status_code=201)
    async def create_session(
        body: CreateSession,
        request: Request,
        idempotency_key: str = Header(alias="Idempotency-Key"),
        _auth: None = Depends(require_bearer),
    ) -> JSONResponse:
        if not idempotency_key.strip():
            raise HTTPException(422, "Idempotency-Key must be non-empty")
        if body.input_type == "transcript":
            problem = transcript_problem(body.idea)
            if problem is not None:
                raise HTTPException(422, problem)
        api_key, model_override, tenant_id = resolve_byok_context(request, route_kind="app")
        settings: Settings = request.app.state.settings
        request.app.state.rate_limiter.check(
            request.client.host if request.client else "anon"
        )
        r = repos(request)
        await enforce_daily_spend(r["sessions"], settings.spend_cap_usd_per_day, tenant_id=tenant_id)
        session_id, created = await r["sessions"].create_idempotent(
            body.idea, idempotency_key, input_type=body.input_type, tenant_id=tenant_id
        )
        if api_key or model_override:
            keys_map = getattr(request.app.state, "ephemeral_keys", {})
            keys_map[session_id] = (api_key, model_override)
        if created:
            SESSIONS_CREATED.inc()
            if body.input_type == "transcript":
                get_logger("api").info("session_created", session_id=session_id, input_type="transcript")
                event_payload: dict[str, object] = {
                    "input_type": "transcript",
                    "length": len(body.idea),
                    "single_round_questions": body.single_round_questions,
                }
            else:
                get_logger("api").info("session_created", session_id=session_id)
                event_payload = {
                    "idea": body.idea[:200],
                    "single_round_questions": body.single_round_questions,
                }
            await r["events"].append(session_id, "session_created", event_payload)
            await r["jobs"].enqueue(session_id)
        session = await r["sessions"].get(session_id, tenant_id=tenant_id)
        assert session is not None
        code = 201 if created else 200
        return JSONResponse({"id": session_id, "status": session["status"]}, status_code=code)

    @app.get("/sessions")
    async def list_sessions(request: Request, limit: int = 50) -> JSONResponse:
        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        rows = await repos(request)["sessions"].list_recent(tenant_id=tenant_id, limit=limit)
        return JSONResponse({"sessions": [
            {"id": r["id"], "status": r["status"], "current_version": r["current_version"],
             "idea": r["idea"][:80], "created_at": r["created_at"]} for r in rows
        ]})

    @app.get("/sessions/{session_id}")
    async def get_session(session_id: str, request: Request) -> JSONResponse:
        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        session = await repos(request)["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        return JSONResponse(session)

    @app.post("/sessions/{session_id}/answers")
    async def post_answers(session_id: str, body: AnswersIn, request: Request) -> JSONResponse:
        from app.security import validate_byok_model
        from app.speech.readiness import YOU_DECIDE_ANSWER

        skip_with_defaults = bool(body.use_defaults or body.skip_remaining)
        if not body.answers and not skip_with_defaults:
            raise HTTPException(
                422, "answers must be non-empty unless use_defaults or skip_remaining is true"
            )

        api_key, model_override, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        hdr_model_override = validate_byok_model(request.headers.get("x-model-override"))
        eff_model = model_override or hdr_model_override
        r = repos(request)
        session = await r["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        if session["status"] != "awaiting_user":
            raise HTTPException(409, f"cannot answer in state {session['status']}")
        if api_key or eff_model:
            keys_map = getattr(request.app.state, "ephemeral_keys", {})
            keys_map[session_id] = (api_key, eff_model)
        answered = 0
        for item in body.answers:
            if await r["questions"].answer(session_id, item.id, item.answer):
                answered += 1
        if skip_with_defaults:
            unanswered = await r["questions"].list_unanswered(session_id)
            for q in unanswered:
                if await r["questions"].answer(session_id, q["id"], YOU_DECIDE_ANSWER):
                    answered += 1
        if answered == 0 and not skip_with_defaults:
            raise HTTPException(422, "no matching unanswered questions")
        remaining = await r["questions"].list_unanswered(session_id)
        await r["events"].append(
            session_id,
            "answers_received",
            {"answered": answered, "used_defaults": skip_with_defaults},
        )
        await r["jobs"].enqueue(session_id)  # worker moves awaiting_user -> analyzing
        return JSONResponse({"answered": answered, "remaining": len(remaining)})

    @app.post("/sessions/{session_id}/cancel")
    async def cancel(session_id: str, request: Request) -> JSONResponse:
        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        session = await repos(request)["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        try:
            await cancel_session(ctx(request), session_id)
        except InvalidTransition as exc:
            raise HTTPException(409, str(exc)) from exc
        return JSONResponse({"id": session_id, "status": "cancelled"})

    @app.post("/sessions/{session_id}/revisions")
    async def post_revision(session_id: str, body: RevisionIn, request: Request) -> JSONResponse:
        api_key, model_override, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        r = repos(request)
        session = await r["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        if session["status"] != "ready":
            raise HTTPException(409, f"can only revise a ready session (now {session['status']})")
        if api_key or model_override:
            keys_map = getattr(request.app.state, "ephemeral_keys", {})
            keys_map[session_id] = (api_key, model_override)
        try:
            from app.pipeline.orchestrator import _move
            from app.pipeline.states import State

            await _move(ctx(request), session_id, State.revising)
        except InvalidTransition as exc:
            raise HTTPException(409, str(exc)) from exc
        await r["jobs"].enqueue(
            session_id,
            kind="revision",
            payload={"feedback": body.feedback, "type": body.type},
        )
        return JSONResponse({"id": session_id, "status": "revising"}, status_code=202)

    @app.get("/sessions/{session_id}/diff")
    async def get_diff(
        session_id: str, request: Request, from_version: int | None = None, to_version: int | None = None
    ) -> JSONResponse:
        from app.diffing.diff import diff_packages

        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        r = repos(request)
        latest = await r["sessions"].get(session_id, tenant_id=tenant_id)
        if latest is None:
            raise HTTPException(404, "session not found")
        to_v = to_version or latest["current_version"]
        from_v = from_version or (to_v - 1 if to_v and to_v > 1 else to_v)
        if not to_v or not from_v:
            raise HTTPException(404, "no versions to diff")
        old = await VersionsRepo(request.app.state.pool).get(session_id, from_v)
        new = await VersionsRepo(request.app.state.pool).get(session_id, to_v)
        if old is None or new is None:
            raise HTTPException(404, "version not found")
        return JSONResponse(diff_packages(old, new))

    @app.get("/sessions/{session_id}/questions")
    async def get_questions(session_id: str, request: Request) -> JSONResponse:
        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        session = await repos(request)["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        questions = await repos(request)["questions"].list_unanswered(session_id)
        return JSONResponse({"questions": questions})

    @app.get("/sessions/{session_id}/events")
    async def get_events(
        session_id: str,
        request: Request,
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    ) -> StreamingResponse:
        api_key, model_override, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        session = await repos(request)["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        last_seq = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
        events = repos(request)["events"]

        serverless_runner = None
        settings: Settings = request.app.state.settings
        if settings.is_serverless_pipeline():
            from app.security import validate_byok_model

            keys_map = getattr(request.app.state, "ephemeral_keys", {})
            stored_key, stored_model = keys_map.get(session_id, (None, None))
            hdr_model_override = validate_byok_model(request.headers.get("x-model-override"))
            eff_key = api_key or stored_key
            eff_model = model_override or hdr_model_override or stored_model
            jobs_repo = repos(request)["jobs"]
            pctx = ctx(request, api_key=eff_key, model_override=eff_model)

            async def _run_serverless() -> None:
                job = await jobs_repo.claim_for_session(session_id)
                if job is None:
                    return
                try:
                    if job["kind"] == "revision":
                        p = job.get("payload") or {}
                        await run_revision_job(
                            pctx, session_id, p.get("feedback", ""), p.get("type", "change_request")
                        )
                    else:
                        await run_pipeline_job(pctx, session_id)
                    await jobs_repo.complete(job["id"])
                except Exception:
                    await jobs_repo.fail_dead(job["id"])
                    raise
                finally:
                    keys_map.pop(session_id, None)

            serverless_runner = _run_serverless

        return sse_response(
            request, session_id, events, last_seq, serverless_runner=serverless_runner
        )

    @app.get("/sessions/{session_id}/export")
    async def export_session(
        session_id: str, request: Request, format: str = "json", version: int | None = None
    ) -> Response:
        _, _, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=False
        )
        session = await repos(request)["sessions"].get(session_id, tenant_id=tenant_id)
        if session is None:
            raise HTTPException(404, "session not found")
        v = version or session["current_version"]
        if not v:
            raise HTTPException(404, "no versions yet")
        package = await VersionsRepo(request.app.state.pool).get(session_id, v)
        if package is None:
            raise HTTPException(404, f"version {v} not found")
        if format == "json":
            return Response(package and json.dumps(package, indent=2), media_type="application/json")
        if format == "markdown":
            return Response(to_markdown(package), media_type="text/markdown")
        if format in ("openapi", "yaml"):
            return Response(to_openapi_yaml(package), media_type="application/yaml")
        raise HTTPException(422, f"unknown format {format!r} (json|markdown|openapi)")

    app.state.insights_cache = {}
    app.include_router(build_proxy_router(app))
    app.include_router(build_ui_router(app))

    @app.get("/", include_in_schema=False)
    async def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/ui/", status_code=307)

    @app.get("/ui", include_in_schema=False)
    async def ui_redirect() -> RedirectResponse:
        return RedirectResponse(url="/ui/", status_code=307)

    ui_dir = Path(__file__).resolve().parent / "ui"
    if ui_dir.is_dir():
        app.mount("/ui", StaticFiles(directory=str(ui_dir), html=True), name="ui")
    # Mount Streamable HTTP /mcp AFTER all FastAPI routes so it never shadows
    # /healthz, /ui, /v1/*, or /sessions
    app.mount("/", build_mcp_app())
    return app


app = create_app()
