"""DB-backed pipeline runner: state machine + stage persistence + resume (M4.3/M4.4).

Every state change goes through transition(); stages are skipped on resume
only when status='done' AND input_hash matches (PRD 5.8). Stage hashes chain:
each stage's hash covers its upstream stages' computed hashes, so the chain is
reproducible across processes without extra reads.

Transcript sessions (speech-to-spec port) run the same sequence with a lint
stage in front: the lint's clarifying questions are the session's first
question round, and its findings plus the answers become the resolved brief
the downstream stages read.
"""
from __future__ import annotations

from typing import Any, Callable

from app.gateway.base import CompletionResult, Gateway, GatewayError, GatewayRateLimited
from app.pipeline.hashing import input_hash
from app.pipeline.prompts import render
from app.pipeline.states import InvalidTransition, State, transition
from app.schemas.package import Contract, MasterSpec, SpecPackage, ValidationReport
from app.speech.brief import build_brief, gate_from_lint, merge_gate
from app.speech.enrich import (
    assemble_section,
    run_diagrams,
    run_speech_spec,
    run_test_cases,
    spec_source,
)
from app.speech.lint import lint_transcript
from app.speech.schemas import Diagrams, LintResult, SpeechSpec, TestCases
from app.stages.analyzer import IdeaAnalysis, run_analyzer
from app.stages.classifier import ClassifierOutput, run_classifier
from app.stages.contract import run_contract
from app.stages.decomposer import run_decomposer
from app.stages.question_gate import GateOutcome, run_question_gate
from app.stages.spec_writer import run_spec_writer
from app.storage.repos import (
    EventsRepo,
    QuestionsRepo,
    SessionsRepo,
    StagesRepo,
    VersionsRepo,
)
from app.validators.consistency import check_consistency
from app.validators.openapi_lint import lint_openapi


def active_config_version() -> str:
    """Return the active models.yaml profile name (default 'single_model')."""
    from app.gateway.config import resolve_config_name

    return resolve_config_name()


class PipelineContext:
    def __init__(self, pool, gateway: Gateway, max_questions: int = 3) -> None:
        self.gateway = gateway
        self.max_questions = max_questions
        self.sessions = SessionsRepo(pool)
        self.stages = StagesRepo(pool)
        self.versions = VersionsRepo(pool)
        self.questions = QuestionsRepo(pool)
        self.events = EventsRepo(pool)

    def config_version(self) -> str:
        return active_config_version()

    def model_for(self, stage_key: str) -> str:
        from app.gateway.config import load_models_config

        return load_models_config().for_stage(stage_key).model


def _ih(ctx: PipelineContext, stage_key: str, upstream: dict[str, str], payload: dict | None) -> str:
    prompt_version, _ = render(stage_key)
    model = ctx.model_for(stage_key)
    return input_hash(stage_key, prompt_version, model, ctx.config_version(), upstream, payload)


async def run_stage(
    ctx: PipelineContext,
    session_id: str,
    stage_key: str,
    ih: str,
    fn: Callable[[], tuple[Any, CompletionResult]],
) -> dict[str, Any]:
    """Resume-aware stage execution; returns the stage output dict.

    Stage functions are synchronous (the gateway protocol is sync); DB I/O
    around them is async.
    """
    existing = await ctx.stages.get_done(session_id, stage_key)
    if existing is not None and existing["input_hash"] == ih:
        return dict(existing["output"])
    model_obj, res = fn()
    await ctx.stages.save(
        session_id,
        stage_key,
        ih,
        model_obj.model_dump(),
        res.model,
        res.usage.prompt_tokens,
        res.usage.completion_tokens,
        res.cost_usd,
        res.latency_ms,
    )
    await ctx.sessions.add_spend(session_id, res.cost_usd or 0.0)
    from app.observability import record_stage_call

    record_stage_call(
        stage_key, res.model, res.usage.prompt_tokens, res.usage.completion_tokens,
        res.cost_usd, res.latency_ms,
    )
    return model_obj.model_dump()


async def _move(ctx: PipelineContext, session_id: str, target: State) -> None:
    session = await ctx.sessions.get(session_id)
    assert session is not None, f"session {session_id} vanished"
    current = State(session["status"])
    transition(current, target)
    await ctx.sessions.set_status(session_id, target.value)
    await ctx.events.append(
        session_id, "state_changed", {"from": current.value, "to": target.value}
    )


async def _pause_for_answers(ctx: PipelineContext, session_id: str) -> bool:
    """True when unanswered questions remain; the session then waits in awaiting_user."""
    if not await ctx.questions.list_unanswered(session_id):
        return False
    session = await ctx.sessions.get(session_id)
    assert session is not None
    if State(session["status"]) is State.analyzing:
        await _move(ctx, session_id, State.awaiting_user)
    return True


async def _run_lint(ctx: PipelineContext, session_id: str, transcript: str) -> tuple[LintResult, str, bool]:
    """(lint, input_hash, computed_now). computed_now is False when a cached stage was reused."""
    ih = _ih(ctx, "lint", {}, {"transcript": transcript})
    cached = await ctx.stages.get_done(session_id, "lint")
    out = await run_stage(
        ctx, session_id, "lint", ih, lambda: lint_transcript(ctx.gateway, transcript)
    )
    fresh = cached is None or cached["input_hash"] != ih
    return LintResult.model_validate(out), ih, fresh


async def _enrich_speech(
    ctx: PipelineContext,
    session_id: str,
    package: SpecPackage,
    brief: str,
    lint: LintResult,
    upstream: dict[str, str],
) -> None:
    """speech_spec -> test_cases -> diagrams, each persisted through run_stage.

    Best-effort: a permanent gateway failure adds a validation warning and the
    section stays lighter; a rate limit propagates so the worker retries the job.
    """
    warnings: list[str] = []

    async def attempt(stage_key: str, ih: str, fn: Callable[[], tuple[Any, CompletionResult]]) -> Any:
        try:
            return await run_stage(ctx, session_id, stage_key, ih, fn)
        except GatewayError as exc:
            if isinstance(exc, GatewayRateLimited):
                raise
            warnings.append(f"{stage_key} skipped: {str(exc)[:200]}")
            return None

    spec_ih = _ih(ctx, "speech_spec", upstream, {"brief": brief})
    spec_out = await attempt(
        "speech_spec", spec_ih, lambda: run_speech_spec(ctx.gateway, brief)
    )
    speech_spec = SpeechSpec.model_validate(spec_out) if spec_out is not None else None
    source = spec_source(package.master_spec, speech_spec)
    enrich_upstream = {**upstream, "speech_spec": spec_ih}
    tests_out = await attempt(
        "test_cases",
        _ih(ctx, "test_cases", enrich_upstream, None),
        lambda: run_test_cases(ctx.gateway, source),
    )
    diagrams_out = await attempt(
        "diagrams",
        _ih(ctx, "diagrams", enrich_upstream, None),
        lambda: run_diagrams(ctx.gateway, source),
    )
    package.speech = assemble_section(
        lint,
        package.master_spec,
        speech_spec,
        TestCases.model_validate(tests_out).test_cases if tests_out is not None else [],
        Diagrams.model_validate(diagrams_out) if diagrams_out is not None else None,
    )
    package.validation.warnings.extend(warnings)


async def run_pipeline_job(ctx: PipelineContext, session_id: str) -> str:
    """Drive one session from its current state toward ready/awaiting_user.

    Returns the state it ended in. Safe to re-run: done stages with matching
    input_hash are skipped.
    """
    session = await ctx.sessions.get(session_id)
    if session is None:
        raise KeyError(session_id)
    idea = await ctx.sessions.idea(session_id)
    is_transcript = session.get("input_type") == "transcript"
    status = State(session["status"])
    if status in (State.ready, State.failed, State.cancelled):
        return status.value  # nothing to do without a revision request (Phase 5)
    if status is State.queued:
        await _move(ctx, session_id, State.analyzing)

    initial_events = await ctx.events.after(session_id, 0, limit=5)
    single_round = any(
        ev.get("type") == "session_created" and bool((ev.get("payload") or {}).get("single_round_questions"))
        for ev in initial_events
    )
    round_max_q = 5 if single_round else ctx.max_questions

    lint: LintResult | None = None
    lint_gate = GateOutcome()
    analyzer_upstream: dict[str, str] = {}
    if is_transcript:
        lint, ih_lint, fresh = await _run_lint(ctx, session_id, idea)
        lint_gate = gate_from_lint(lint, round_max_q)
        if lint_gate.questions:
            await ctx.questions.upsert(session_id, [q.model_dump() for q in lint_gate.questions])
        if fresh:
            await ctx.events.append(session_id, "lint_completed", {
                "self_corrections": len(lint.self_corrections),
                "contradictions": len(lint.contradictions),
                "missing_decisions": len(lint.missing_decisions),
                "questions": len(lint_gate.questions),
            })
        if await _pause_for_answers(ctx, session_id):
            return State.awaiting_user.value
        idea = build_brief(idea, lint, await ctx.questions.answers_by_id(session_id), round_max_q)
        analyzer_upstream = {"lint": ih_lint}

    ih_analyzer = _ih(ctx, "analyzer", analyzer_upstream, {"idea": idea})
    analyzer_out = await run_stage(
        ctx, session_id, "analyzer", ih_analyzer, lambda: run_analyzer(ctx.gateway, idea)
    )
    analysis = IdeaAnalysis.model_validate(analyzer_out)

    ih_classifier = _ih(ctx, "classifier", {"analyzer": ih_analyzer}, None)
    classifier_out = await run_stage(
        ctx, session_id, "classifier", ih_classifier, lambda: run_classifier(ctx.gateway, analysis)
    )
    labels = ClassifierOutput.model_validate(classifier_out)
    gate: GateOutcome = run_question_gate(analysis, labels.labels, max_questions=round_max_q)
    if lint is not None:
        if single_round:
            from app.schemas.package import Assumption

            # Single-round mode: never pause a second time after lint questions;
            # convert any remaining analyzer gate questions into explicit Assumptions.
            next_a = len(lint_gate.assumptions) + len(gate.assumptions) + 1
            extra_assumptions = list(gate.assumptions)
            for q in gate.questions:
                extra_assumptions.append(
                    Assumption(
                        id=f"A{next_a}",
                        text=q.text,
                        rationale="Single-round mode: resolved with conservative smart default.",
                        category=q.category,
                        overridable=True,
                    )
                )
                next_a += 1
            gate = GateOutcome(
                questions=[],
                assumptions=[*lint_gate.assumptions, *extra_assumptions],
            )
        else:
            gate = merge_gate(lint_gate, gate)  # a second round only for what the lint round left open

    if gate.questions:
        await ctx.questions.upsert(session_id, [q.model_dump() for q in gate.questions])
    if await _pause_for_answers(ctx, session_id):
        return State.awaiting_user.value

    answers = await ctx.questions.answers(session_id)
    session = await ctx.sessions.get(session_id)
    assert session is not None
    if State(session["status"]) is State.awaiting_user:
        await _move(ctx, session_id, State.analyzing)

    await _move(ctx, session_id, State.drafting)
    ih_spec = _ih(
        ctx, "spec_writer",
        {"analyzer": ih_analyzer, "classifier": ih_classifier}, {"answers": answers},
    )
    spec_out = await run_stage(
        ctx, session_id, "spec_writer", ih_spec,
        lambda: run_spec_writer(ctx.gateway, idea, answers, [a.model_dump() for a in gate.assumptions]),
    )
    master = MasterSpec.model_validate(spec_out)

    ih_contract = _ih(ctx, "contract", {"spec_writer": ih_spec}, None)
    contract_out = await run_stage(
        ctx, session_id, "contract", ih_contract, lambda: run_contract(ctx.gateway, master.model_dump())
    )
    contract = Contract.model_validate(contract_out)

    ih_decomp = _ih(ctx, "decomposer", {"spec_writer": ih_spec, "contract": ih_contract}, None)
    subs_out = await run_stage(
        ctx, session_id, "decomposer", ih_decomp, lambda: run_decomposer(ctx.gateway, master, contract)
    )

    await _move(ctx, session_id, State.validating)
    existing_version = await ctx.versions.latest_version(session_id)
    version = (existing_version or 0) + 1
    draft = SpecPackage(
        session_id=session_id,
        version=version,
        master_spec=master,
        assumptions=gate.assumptions,
        open_questions=[],
        sub_specs=subs_out.get("sub_specs", {}),
        contract=contract,
        validation=ValidationReport(warnings=[]),
    )
    lint_errors = lint_openapi(contract.openapi)
    consistency_warnings = check_consistency(draft)
    draft.validation = ValidationReport(
        schema_ok=True,
        openapi_lint_ok=not lint_errors,
        consistency_ok=not consistency_warnings,
        warnings=lint_errors + consistency_warnings,
    )
    if lint is not None:
        await _enrich_speech(ctx, session_id, draft, idea, lint, {"spec_writer": ih_spec})
    inserted = await ctx.versions.insert(session_id, version, draft.model_dump(), "initial")
    if inserted:
        await ctx.events.append(session_id, "version_created", {"version": version})
    await _move(ctx, session_id, State.ready)
    await ctx.sessions.set_status(session_id, State.ready.value, current_version=version)
    return State.ready.value


async def cancel_session(ctx: PipelineContext, session_id: str) -> None:
    session = await ctx.sessions.get(session_id)
    if session is None:
        raise KeyError(session_id)
    await _move(ctx, session_id, State.cancelled)


async def run_revision_job(
    ctx: PipelineContext, session_id: str, feedback: str, created_from: str
) -> str:
    """Apply change_request/failure_report: ready -> revising -> ... -> ready @ vN+1."""
    from app.diffing.diff import diff_packages
    from app.stages.revision import run_revision

    session = await ctx.sessions.get(session_id)
    assert session is not None
    status = State(session["status"])
    if status is State.ready:
        await _move(ctx, session_id, State.revising)  # direct/API-less invocation
    elif status is not State.revising:
        raise InvalidTransition(f"cannot revise from {status.value}")

    idea = await ctx.sessions.idea(session_id)
    prev_version = await ctx.versions.latest_version(session_id)
    if prev_version is None:
        raise ValueError(f"session {session_id} has no version to revise")
    prev_pkg = await ctx.versions.get(session_id, prev_version)
    assert prev_pkg is not None
    prev_master = MasterSpec.model_validate(prev_pkg["master_spec"])

    # Transcript sessions revise the resolved brief; the lint itself is unchanged.
    lint: LintResult | None = None
    if session.get("input_type") == "transcript":
        previous = prev_pkg.get("speech") or {}
        lint = LintResult.model_validate(previous["lint"]) if previous.get("lint") else LintResult()
        idea = build_brief(
            idea, lint, await ctx.questions.answers_by_id(session_id), ctx.max_questions,
            change_request=f"({created_from}) {feedback}",
        )

    new_version = prev_version + 1
    rev_ih = _ih(
        ctx, "revision", {"prev_version": str(prev_version)},
        {"feedback": feedback, "type": created_from},
    )
    revision_out = await run_stage(
        ctx, session_id, "revision", rev_ih,
        lambda: run_revision(ctx.gateway, idea, prev_master, feedback, created_from),
    )
    master = MasterSpec.model_validate(revision_out)
    contract_out = await run_stage(
        ctx, session_id, "contract", _ih(ctx, "contract", {"revision": rev_ih}, None),
        lambda: run_contract(ctx.gateway, master.model_dump(), version=new_version),
    )
    contract = Contract.model_validate(contract_out)
    contract_ih = _ih(ctx, "contract", {"revision": rev_ih}, None)
    subs_out = await run_stage(
        ctx, session_id, "decomposer",
        _ih(ctx, "decomposer", {"revision": rev_ih, "contract": contract_ih}, None),
        lambda: run_decomposer(ctx.gateway, master, contract),
    )

    package = SpecPackage(
        session_id=session_id,
        version=new_version,
        master_spec=master,
        assumptions=[],
        open_questions=[],
        sub_specs=subs_out.get("sub_specs", {}),
        contract=contract,
        validation=ValidationReport(warnings=[]),
    )
    await _move(ctx, session_id, State.validating)
    diff = diff_packages(prev_pkg, package.model_dump())
    package.diff_from_previous = diff
    lint_errors = lint_openapi(contract.openapi)
    consistency_warnings = check_consistency(package)
    package.validation = ValidationReport(
        schema_ok=True,
        openapi_lint_ok=not lint_errors,
        consistency_ok=not consistency_warnings,
        warnings=lint_errors + consistency_warnings,
    )
    if lint is not None:
        await _enrich_speech(ctx, session_id, package, idea, lint, {"revision": rev_ih})
    inserted = await ctx.versions.insert(session_id, new_version, package.model_dump(), created_from)
    if inserted:
        await ctx.events.append(
            session_id, "version_created", {"version": new_version, "breaking": diff["breaking"]}
        )
    await _move(ctx, session_id, State.ready)
    await ctx.sessions.set_status(session_id, State.ready.value, current_version=new_version)
    return State.ready.value
