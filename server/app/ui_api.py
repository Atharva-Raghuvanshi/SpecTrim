"""UI API (WP9): read-only JSON endpoints under /ui/api/.

Demo data (UI_DEMO=1) comes ONLY from the proxy_demo_requests table and is
always flagged demo=true; /stats and measured-benchmark numbers never include it.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.gateway.base import GatewayError, GatewayRateLimited, call_gateway
from app.optimizer.cache import SavingsLedger
from app.security import redact_secrets, require_bearer, resolve_byok_context

EVALS_RESULTS = Path(__file__).resolve().parents[2] / "evals" / "results"
BUNDLED_BENCHMARKS = Path(__file__).resolve().parent / "benchmarks"


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    range: Literal["1h", "24h", "7d"] = "24h"


def _demo_enabled() -> bool:
    return os.environ.get("UI_DEMO", "0") == "1"


def _validate_range(rng: str | None) -> str:
    if rng not in ("1h", "24h", "7d"):
        raise HTTPException(422, "range must be one of 1h, 24h, 7d")
    return rng


def _redact(text: str) -> str:
    return redact_secrets(text)


def _safe_grafana_url(request: Request) -> str | None:
    settings = getattr(request.app.state, "settings", None)
    raw = (getattr(settings, "grafana_url", "") or os.environ.get("GRAFANA_URL", "")).strip()
    if raw.startswith(("http://", "https://")):
        return raw
    return None


def _llm_key_configured(request: Request) -> bool:
    if getattr(request.app.state, "allow_ui_llm", False):
        return True
    settings = getattr(request.app.state, "settings", None)
    keys = [
        getattr(settings, "gemini_api_key", "") if settings else "",
        getattr(settings, "groq_api_key", "") if settings else "",
        os.environ.get("GEMINI_API_KEY", ""),
        os.environ.get("GROQ_API_KEY", ""),
    ]
    return any(isinstance(k, str) and k.strip() for k in keys)


def _compact_facts(summary: dict, passes: list[dict], demo: bool) -> dict:
    return {
        "range": summary.get("range", "24h"),
        "demo": demo,
        "requests": int(summary.get("requests", 0)),
        "cache_hits": int(summary.get("cache_hits", 0)),
        "cache_hit_rate": float(summary.get("cache_hit_rate", 0.0)),
        "passthroughs": int(summary.get("passthroughs", 0)),
        "prompt_tokens_baseline_est": int(summary.get("prompt_tokens_baseline_est", 0)),
        "prompt_tokens_actual": int(summary.get("prompt_tokens_actual", 0)),
        "tokens_saved_est": int(summary.get("tokens_saved_est", 0)),
        "tokens_saved_pct_est": float(summary.get("tokens_saved_pct_est", 0.0)),
        "cache_hit_tokens_saved_est": int(summary.get("cache_hit_tokens_saved_est", 0)),
        "pass_tokens_saved_est": int(summary.get("pass_tokens_saved_est", 0)),
        "residual_tokens_delta_est": int(summary.get("residual_tokens_delta_est", 0)),
        "completion_tokens": int(summary.get("completion_tokens", 0)),
        "reasoning_tokens": int(summary.get("reasoning_tokens", 0)),
        "excluded_count": int(summary.get("excluded_count", 0)),
        "latency_p95_ms": int(summary.get("latency_p95_ms", 0)),
        "invalid_after_pass_events": int(summary.get("invalid_after_pass_events", 0)),
        "invalid_original_events": int(summary.get("invalid_original_events", 0)),
        "cost_saved_usd": summary.get("cost_saved_usd"),
        "by_mode": summary.get("by_mode", {}),
        "top_passes": [
            {"pass": p.get("pass"), "tokens_saved_est": int(p.get("tokens_saved_est", 0)),
             "uses": int(p.get("uses", 0))}
            for p in passes[:5]
        ],
    }


def _deterministic_answer(question: str, facts: dict) -> str:
    q = question.lower()
    reqs = facts["requests"]
    rng = facts["range"]
    if reqs == 0:
        return f"No proxy requests were recorded in the last {rng} yet."
    saved = facts["tokens_saved_est"]
    pct = facts["tokens_saved_pct_est"]
    hits = facts["cache_hits"]
    rate = facts["cache_hit_rate"]
    pt = facts["passthroughs"]
    p95 = facts["latency_p95_ms"]
    cache_saved = facts["cache_hit_tokens_saved_est"]
    pass_saved = facts["pass_tokens_saved_est"]
    residual = facts.get("residual_tokens_delta_est", 0)
    delta_phrase = (
        f"saved an estimated {saved:,} prompt tokens ({pct}%)"
        if saved >= 0
        else f"increased prompt tokens by an estimated {-saved:,} (+{-pct}%)"
    )
    if any(w in q for w in ("cache", "p9", "hit")):
        return (
            f"Cache hit rate is {rate}% ({hits} of {reqs} requests) over the last {rng}. "
            f"P9 cache hits accounted for {cache_saved:,} estimated prompt tokens vs "
            f"{pass_saved:,} from compaction passes (tokenizer/residual delta: {residual:,})."
        )
    if "passthrough" in q:
        pt_note = (
            "Click the Passthroughs tile to filter Recent requests."
            if pt > 0
            else "All requests ran through the optimizer."
        )
        return (
            f"There were {pt} passthrough request(s) out of {reqs} total in the last {rng}. {pt_note}"
        )
    if any(w in q for w in ("latency", "slow", "p95", "ms")):
        return f"Added proxy latency p95 is {p95} ms across {reqs} requests in the last {rng}."
    if any(w in q for w in ("cost", "price", "usd", "$")):
        cost = facts["cost_saved_usd"]
        if cost is None:
            return (
                f"Cost saved is unpriced for the last {rng} because the provider did not report pricing. "
                f"By volume, requests {delta_phrase}."
            )
        return f"Estimated cost saved is ${cost:.4f} over the last {rng} ({delta_phrase})."
    if any(w in q for w in ("pass", "compact", "funnel")):
        top = facts["top_passes"]
        top_txt = (
            ", ".join(f"{p['pass']} ({p['tokens_saved_est']:,} est)" for p in top)
            if top
            else "none applied"
        )
        return (
            f"Over the last {rng}, baseline prompt estimate was {facts['prompt_tokens_baseline_est']:,} "
            f"and actual prompt input was {facts['prompt_tokens_actual']:,} ({delta_phrase}). "
            f"Compaction passes saved {pass_saved:,} est ({top_txt}); "
            f"P9 cache hits accounted for {cache_saved:,} est."
        )
    return (
        f"In the last {rng} ({reqs} requests): {delta_phrase} "
        f"(baseline-est {facts['prompt_tokens_baseline_est']:,} -> "
        f"actual {facts['prompt_tokens_actual']:,}), "
        f"cache hit rate {rate}% ({hits} hits), {pt} passthroughs, p95 added latency {p95} ms."
    )


def _deterministic_insight(
    facts: dict, date_iso: str, demo: bool, *, has_key: bool = False
) -> dict:
    rng = facts["range"]
    reqs = facts["requests"]
    if demo:
        return {
            "date": date_iso,
            "range": rng,
            "demo": True,
            "cached": True,
            "source": "demo_canned",
            "title": "Demo traffic snapshot",
            "insight": (
                f"Showing seeded demo rows ({reqs} requests, {facts['cache_hit_rate']}% cache hit rate). "
                "Demo insights are canned and never represent measured benchmark results."
            ),
            "highlights": [
                f"P9 cache hits: {facts['cache_hits']} / {reqs} requests",
                f"Passthroughs: {facts['passthroughs']} · p95 latency: {facts['latency_p95_ms']} ms",
            ],
            "note": "Demo mode active (UI_DEMO=1) — canned insight, no LLM called.",
        }
    if reqs == 0:
        note = (
            "No proxy traffic yet — deterministic summary."
            if has_key
            else "No LLM API key configured — deterministic summary from live ledger metrics."
        )
        return {
            "date": date_iso,
            "range": rng,
            "demo": False,
            "cached": False,
            "source": "deterministic_fallback",
            "title": "Waiting for proxy traffic",
            "insight": (
                f"No requests recorded in the last {rng}. "
                "Point a client at /v1 to populate the ledger."
            ),
            "highlights": [
                "Connect tab has copy-ready OpenAI, Anthropic, and MCP snippets",
                "Real benchmark numbers remain separate under Measured benchmark",
            ],
            "note": note,
        }
    saved = facts["tokens_saved_est"]
    pct = facts["tokens_saved_pct_est"]
    title = (
        f"Estimated {pct}% prompt token savings"
        if saved >= 0
        else f"Net prompt increase (+{-pct}%)"
    )
    highlights = [
        f"P9 cache: {facts['cache_hits']} hits ({facts['cache_hit_rate']}%) · "
        f"Passes: {facts['pass_tokens_saved_est']:,} est · "
        f"Residual: {facts.get('residual_tokens_delta_est', 0):,} est",
        f"Added latency p95: {facts['latency_p95_ms']} ms · "
        f"Validity-guard: {facts['invalid_after_pass_events']} / {facts['invalid_original_events']}",
    ]
    if facts["passthroughs"] > 0:
        highlights.append(f"{facts['passthroughs']} passthrough request(s) bypassed compaction")
    if facts["excluded_count"] > 0:
        highlights.append(f"{facts['excluded_count']} older unmeasured row(s) excluded from prompt delta")
    return {
        "date": date_iso,
        "range": rng,
        "demo": False,
        "cached": False,
        "source": "deterministic_fallback",
        "title": title,
        "insight": _deterministic_answer("summary", facts),
        "highlights": highlights,
        "note": "No LLM API key configured — deterministic summary from live ledger metrics.",
    }


def _check_ui_rate_limit(request: Request) -> None:
    limiter = getattr(request.app.state, "rate_limiter", None)
    if limiter is not None:
        key = request.client.host if request.client else "anon"
        limiter.check(f"ui:{key}")


def build_ui_router(app):  # type: ignore[no-untyped-def]
    router = APIRouter(prefix="/ui/api")

    def _ledger(request: Request, demo: bool) -> SavingsLedger:
        return SavingsLedger(request.app.state.pool)

    @router.get("/summary")
    async def summary(request: Request, range: str = "24h") -> dict:
        rng = _validate_range(range)
        demo = _demo_enabled()
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        ledger = SavingsLedger(request.app.state.pool)
        out = await ledger.summary(rng, demo=demo, tenant_id=tenant_id)
        out["demo"] = demo
        return out

    @router.get("/series")
    async def series(request: Request, range: str = "24h") -> dict:
        rng = _validate_range(range)
        demo = _demo_enabled()
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        ledger = SavingsLedger(request.app.state.pool)
        return {"range": rng, "demo": demo,
                "points": await ledger.series(rng, demo=demo, tenant_id=tenant_id)}

    @router.get("/passes")
    async def passes(request: Request, range: str = "24h") -> dict:
        rng = _validate_range(range)
        demo = _demo_enabled()
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        ledger = SavingsLedger(request.app.state.pool)
        return {"range": rng, "demo": demo,
                "passes": await ledger.passes(rng, demo=demo, tenant_id=tenant_id)}

    @router.get("/requests")
    async def requests(request: Request, range: str = "24h",
                       limit: int = 50, offset: int = 0) -> dict:
        rng = _validate_range(range)
        demo = _demo_enabled()
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        ledger = SavingsLedger(request.app.state.pool)
        out = await ledger.recent(
            demo=demo, limit=min(limit, 200), offset=max(0, offset), tenant_id=tenant_id
        )
        out["range"] = rng
        out["demo"] = demo
        return out

    @router.get("/benchmarks")
    async def benchmarks(request: Request) -> dict:
        """Latest measured benchmark cells from evals/results (never demo data).

        Vercel excludes evals/** from the serverless bundle, so proxy_proof_*.json
        falls back to server/app/benchmarks/ only when EVALS_RESULTS does not exist.
        """
        out: dict = {"e4": None, "e5": None, "proxy_proof": None}
        for exp in ("e4", "e5"):
            files = sorted(
                (f for f in EVALS_RESULTS.glob(f"{exp}_*.json")
                 if "diagnosis" not in f.name),
                key=lambda p: p.stat().st_mtime)
            if not files:
                continue
            data = json.loads(files[-1].read_text(encoding="utf-8"))
            out[exp] = {
                "file": files[-1].name,
                "builder_model": data.get("builder_model"),
                "summary": data.get("summary"),
                "paired": data.get("paired"),
                "n_cells": len(data.get("cells", {})),
            }
        proof_dir = EVALS_RESULTS if EVALS_RESULTS.exists() else BUNDLED_BENCHMARKS
        proof_files = sorted(
            proof_dir.glob("proxy_proof_*.json"),
            key=lambda p: p.stat().st_mtime,
        )
        if proof_files:
            out["proxy_proof"] = json.loads(proof_files[-1].read_text(encoding="utf-8"))
        if out["e4"] is None and out["e5"] is None and out["proxy_proof"] is None:
            return {"measured": False, "note": "NOT MEASURED", **out}
        return {"measured": True, **out}

    @router.get("/sessions")
    async def sessions(request: Request, limit: int = 50) -> dict:
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        pool = request.app.state.pool
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT id, status, current_version, idea, created_at FROM sessions "
                "WHERE tenant_id = %s ORDER BY created_at DESC LIMIT %s",
                (tenant_id, min(limit, 200)),
            )
            rows = await cur.fetchall()

            out_sessions = []
            for r in rows:
                sid, status, cur_v, idea, created_at = r
                failure_reason = None
                if status == "failed":
                    await cur.execute(
                        "SELECT payload FROM events WHERE session_id = %s "
                        "AND (type = 'error' OR (type = 'state_changed' AND payload->>'to' = 'failed')) "
                        "ORDER BY seq DESC LIMIT 1",
                        (sid,),
                    )
                    ev = await cur.fetchone()
                    if ev and isinstance(ev[0], dict):
                        p = ev[0]
                        raw_reason = p.get("reason") or p.get("message") or p.get("error") or "pipeline error"
                        failure_reason = redact_secrets(str(raw_reason))[:120]
                    else:
                        failure_reason = "pipeline error"

                out_sessions.append({
                    "id": sid,
                    "status": status,
                    "current_version": cur_v,
                    "idea": idea[:80],
                    "created_at": created_at.isoformat(),
                    "failure_reason": failure_reason,
                })
        return {"sessions": out_sessions}

    @router.get("/sessions/{session_id}")
    async def session_detail(request: Request, session_id: str, version: int | None = None) -> dict:
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        pool = request.app.state.pool
        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT status, current_version FROM sessions WHERE id = %s AND tenant_id = %s",
                (session_id, tenant_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise HTTPException(404, "session not found")
            version = version or row[1] or 1
            await cur.execute(
                "SELECT package FROM versions WHERE session_id = %s AND version = %s",
                (session_id, version),
            )
            pkg = await cur.fetchone()
        if pkg is None:
            raise HTTPException(404, "version not found")
        package = pkg[0]
        return {
            "session_id": session_id, "status": row[0], "version": version,
            "master_spec": package.get("master_spec", {}),
            "assumptions": package.get("assumptions", []),
            "sub_specs": package.get("sub_specs", {}),
            "contract": package.get("contract", {}),
            "validation": package.get("validation", {}),
            "diff_from_previous": package.get("diff_from_previous"),
            "speech": package.get("speech"),
        }

    @router.get("/sessions/{session_id}/openapi.yaml")
    async def session_openapi(request: Request, session_id: str, version: int | None = None):
        _, _, tenant_id = resolve_byok_context(request, route_kind="app", require_key_if_strict=False)
        pool = request.app.state.pool
        import yaml

        async with pool.connection() as conn, conn.cursor() as cur:
            await cur.execute(
                "SELECT status, current_version FROM sessions WHERE id = %s AND tenant_id = %s",
                (session_id, tenant_id),
            )
            row = await cur.fetchone()
            if row is None:
                raise HTTPException(404, "session not found")
            version = version or row[1] or 1
            await cur.execute(
                "SELECT package FROM versions WHERE session_id = %s AND version = %s",
                (session_id, version),
            )
            pkg = await cur.fetchone()
        if pkg is None:
            raise HTTPException(404, "version not found")
        from fastapi import Response

        return Response(
            yaml.safe_dump(pkg[0].get("contract", {}).get("openapi", {}), sort_keys=False),
            media_type="application/yaml",
        )

    @router.get("/health")
    async def health(request: Request) -> dict:
        try:
            pool = request.app.state.pool
            async with pool.connection() as conn, conn.cursor() as cur:
                await cur.execute("SELECT 1")
            return {"ok": True}
        except Exception:
            return {"ok": False}

    @router.get("/config")
    async def ui_config(request: Request) -> dict:
        """Public non-secret UI flags (never exposes API keys or bearer tokens)."""
        settings = getattr(request.app.state, "settings", None)
        return {
            "grafana_url": _safe_grafana_url(request),
            "demo": _demo_enabled(),
            "llm_configured": _llm_key_configured(request),
            "auth_mode": getattr(settings, "auth_mode", "single"),
            "allow_server_key": getattr(settings, "allow_server_key", True),
        }

    @router.post("/ask")
    async def ask_metrics(
        body: AskIn,
        request: Request,
        _auth: None = Depends(require_bearer),
    ) -> dict:
        """Answer a natural-language question grounded strictly in live /ui/api/* metrics."""
        _check_ui_rate_limit(request)
        rng = _validate_range(body.range)
        demo = _demo_enabled()
        api_key, model_override, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=not demo
        )
        ledger = SavingsLedger(request.app.state.pool)
        summary_data = await ledger.summary(rng, demo=demo, tenant_id=tenant_id)
        passes_data = await ledger.passes(rng, demo=demo, tenant_id=tenant_id)
        facts = _compact_facts(summary_data, passes_data, demo=demo)

        gateway = getattr(request.app.state, "gateway", None)
        if gateway is not None and (_llm_key_configured(request) or api_key) and not demo:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are an analytics assistant for Query Optimizer. Answer concisely in 1-3 "
                        "plain-text sentences using ONLY the JSON metrics provided. Never invent "
                        "numbers, never mention API keys, and label baseline tokens as estimates."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({"question": body.question, "metrics": facts}),
                },
            ]
            try:
                res = call_gateway(
                    gateway,
                    "classifier",
                    messages,
                    api_key=api_key,
                    model_override=model_override,
                )
                answer = _redact((res.text or "").strip())
                if answer:
                    return {
                        "question": body.question,
                        "range": rng,
                        "demo": demo,
                        "source": "llm",
                        "model": res.model,
                        "answer": answer[:1200],
                        "facts": facts,
                        "note": "Grounded in live ledger metrics via gateway.",
                    }
            except (GatewayRateLimited, GatewayError, Exception):
                fb_note = (
                    "No proxy traffic yet (LLM unavailable) — deterministic summary from live ledger metrics."
                    if facts["requests"] == 0
                    else "LLM unavailable — showing deterministic summary from live ledger metrics."
                )
                return {
                    "question": body.question,
                    "range": rng,
                    "demo": demo,
                    "source": "deterministic_fallback",
                    "answer": _deterministic_answer(body.question, facts),
                    "facts": facts,
                    "note": fb_note,
                }

        note = (
            "Demo mode active (UI_DEMO=1) — deterministic summary without LLM calls."
            if demo
            else "No LLM API key configured — deterministic summary from live ledger metrics."
        )
        return {
            "question": body.question,
            "range": rng,
            "demo": demo,
            "source": "deterministic_fallback",
            "answer": _deterministic_answer(body.question, facts),
            "facts": facts,
            "note": note,
        }

    @router.get("/insights")
    async def daily_insights(
        request: Request,
        range: str = "24h",
        _auth: None = Depends(require_bearer),
    ) -> dict:
        """Daily cached insight card (canned in demo mode; honest fallback without API key)."""
        _check_ui_rate_limit(request)
        rng = _validate_range(range)
        demo = _demo_enabled()
        api_key, model_override, tenant_id = resolve_byok_context(
            request, route_kind="app", require_key_if_strict=not demo
        )
        today = datetime.date.today().isoformat()
        cache: dict = getattr(request.app.state, "insights_cache", {})
        if not isinstance(cache, dict):
            cache = {}
            request.app.state.insights_cache = cache
        ledger = SavingsLedger(request.app.state.pool)
        summary_data = await ledger.summary(rng, demo=demo, tenant_id=tenant_id)
        cache_key = (tenant_id, today, rng, demo, int(summary_data.get("requests", 0)))
        if cache_key in cache:
            return {**cache[cache_key], "cached": True}

        passes_data = await ledger.passes(rng, demo=demo, tenant_id=tenant_id)
        facts = _compact_facts(summary_data, passes_data, demo=demo)

        if demo:
            payload = _deterministic_insight(facts, today, demo=True)
            cache[cache_key] = payload
            return payload

        has_key = bool(_llm_key_configured(request) or api_key)
        gateway = getattr(request.app.state, "gateway", None)
        if gateway is not None and has_key and facts["requests"] > 0:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "Summarize these Query Optimizer metrics as JSON with keys: "
                        "title (max 8 words), insight (1-2 plain sentences), "
                        "highlights (list of 2 short strings). Use ONLY provided numbers."
                    ),
                },
                {"role": "user", "content": json.dumps(facts)},
            ]
            try:
                res = call_gateway(
                    gateway,
                    "classifier",
                    messages,
                    api_key=api_key,
                    model_override=model_override,
                )
                parsed = json.loads((res.text or "").strip())
                if isinstance(parsed, dict) and parsed.get("insight"):
                    payload = {
                        "date": today,
                        "range": rng,
                        "demo": False,
                        "cached": False,
                        "source": "llm",
                        "model": res.model,
                        "title": _redact(str(parsed.get("title") or "Daily metrics insight"))[:80],
                        "insight": _redact(str(parsed["insight"]))[:600],
                        "highlights": [
                            _redact(str(h))[:160]
                            for h in (parsed.get("highlights") or [])[:4]
                        ],
                        "note": "Daily cached insight grounded in live ledger metrics.",
                    }
                    cache[cache_key] = payload
                    return payload
            except Exception:
                fallback = _deterministic_insight(facts, today, demo=False, has_key=has_key)
                fallback["note"] = "LLM unavailable — showing deterministic daily summary."
                cache[cache_key] = fallback
                return fallback

        payload = _deterministic_insight(facts, today, demo=False, has_key=has_key)
        cache[cache_key] = payload
        return payload

    return router
