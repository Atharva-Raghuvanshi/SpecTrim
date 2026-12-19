"""WP22: Speech-to-spec backend port tests (FakeGateway only, zero live LLM calls)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.gateway.base import CompletionResult, GatewayError, GatewayRateLimited, Usage
from app.gateway.fake import FakeGateway
from app.pipeline.inmemory import NeedsAnswers, run_pipeline
from app.schemas.package import SpecPackage
from app.speech.brief import build_brief, gate_from_lint, merge_gate
from app.speech.build_pack import build_pack
from app.speech.enrich import (
    clean_er_diagram,
    clean_flowchart,
    enrich_speech,
    master_spec_markdown,
    run_test_cases,
)
from app.speech.lint import (
    MAX_TRANSCRIPT_CHARS,
    MIN_TRANSCRIPT_CHARS,
    lint_transcript,
    transcript_problem,
)
from app.speech.readiness import YOU_DECIDE_ANSWER, calculate_readiness_score, is_you_decide
from app.speech.schemas import (
    Contradiction,
    Diagrams,
    LintQuestion,
    MissingDecision,
    TestCase,
)
from app.speech.validate import normalize_text, validate_lint_result, verify_quote
from app.stages.question_gate import GateOutcome
from tests.test_schemas import minimal_package
from tests.test_stages import (
    ANALYSIS_JSON,
    CONTRACT_JSON,
    LABELS_JSON,
    MASTER_JSON,
    DECOMPose_JSON,
)

GOLDEN_PATH = Path(__file__).resolve().parent / "golden" / "speech_golden.json"


class SequenceGateway:
    """Fake gateway that serves queued replies/errors per call for retry tests."""

    def __init__(self, responses: list[str | Exception], cost_usd: float = 0.0025) -> None:
        self._responses = list(responses)
        self._cost_usd = cost_usd
        self.calls: list[dict[str, Any]] = []

    def complete(self, stage: str, messages: list[dict[str, str]]) -> CompletionResult:
        self.calls.append({"stage": stage, "messages": messages})
        if not self._responses:
            raise AssertionError(f"unexpected extra call for stage {stage!r}")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return CompletionResult(
            stage=stage,
            model="fake-speech-model",
            text=item,
            usage=Usage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            latency_ms=1,
            cost_usd=self._cost_usd,
        )


def _golden() -> dict[str, Any]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


def _speech_gateway(g: dict[str, Any]) -> FakeGateway:
    return FakeGateway(
        canned={
            "lint": json.dumps(g["lint"]),
            "analyzer": ANALYSIS_JSON,
            "classifier": LABELS_JSON,
            "spec_writer": MASTER_JSON,
            "contract": CONTRACT_JSON,
            "decomposer": DECOMPose_JSON,
            "speech_spec": json.dumps(g["speech_spec"]),
            "test_cases": json.dumps(g["test_cases"]),
            "diagrams": json.dumps(g["diagrams"]),
        }
    )


def _empty_package() -> SpecPackage:
    return SpecPackage.model_validate(minimal_package())


# --- validate.py ---


def test_normalize_and_verify_quote() -> None:
    norm = normalize_text("No login, at all! Push — reminders?")
    assert norm == "no login at all push reminders"
    assert normalize_text(None) == ""
    assert verify_quote("No login, at all!", norm) is True
    assert verify_quote("absent phrase", norm) is False
    assert verify_quote("   ", norm) is False
    too_long = " ".join(["word"] * 26)
    assert verify_quote(too_long, too_long) is False


def test_validate_lint_result_drops_superseded_and_hallucinated() -> None:
    g = _golden()
    raw = json.loads(json.dumps(g["lint"]))
    raw["self_corrections"].append({
        "id": "sc-bad",
        "earlier_quote": "not in the transcript",
        "final_quote": "also not there",
        "resolution": "should be dropped",
    })
    raw["contradictions"].append({
        "id": "c-bad-sev",
        "severity": "critical",
        "quote_a": "No login at all",
        "quote_b": "Store everything only in local browser storage",
        "why": "invalid severity",
    })
    raw["questions"].append({
        "id": "q-one-opt",
        "question": "Only one option?",
        "relates_to": ["c-1"],
        "options": ["Only"],
    })
    out = validate_lint_result(raw, g["transcript"])
    assert out.dropped_self_corrections == 1
    # c-superseded (restates sc-1) + c-bad-sev (invalid severity)
    assert out.dropped_contradictions == 2
    assert [c.id for c in out.validated.contradictions] == ["c-1", "c-2"]
    assert [q.id for q in out.validated.questions] == ["q-1", "q-2", "q-3"]
    assert out.everything_dropped is False


def test_validate_lint_result_caps_questions_at_five() -> None:
    raw = {
        "missing_decisions": [
            {"id": "md-1", "topic": "Auth", "why_it_matters": "Needed"}
        ],
        "questions": [
            {"id": f"q-{i}", "question": f"Q{i}?", "relates_to": ["md-1"], "options": ["A", "B"]}
            for i in range(7)
        ],
    }
    out = validate_lint_result(raw, "a" * 100)
    assert len(out.validated.questions) == 5


# --- readiness.py ---


def test_readiness_score_baseline_and_answers() -> None:
    contradictions = [
        Contradiction(id="c-1", severity="high", quote_a="a", quote_b="b", why="w"),
        Contradiction(id="c-2", severity="medium", quote_a="c", quote_b="d", why="w"),
    ]
    missing = [MissingDecision(id="md-1", topic="t", why_it_matters="w")]
    questions = [
        LintQuestion(id="Q1", question="q1", relates_to=["c-1"], options=["x", "y"]),
        LintQuestion(id="Q2", question="q2", relates_to=["c-2"], options=["x", "y"]),
        LintQuestion(id="Q3", question="q3", relates_to=["md-1"], options=["x", "y"]),
    ]
    # Baseline: 100 - (15 + 8 + 4) = 73
    s0 = calculate_readiness_score(contradictions, missing, questions, {})
    assert (s0.baseline, s0.current) == (73, 73)

    # Q1 answered (0 penalty), Q2 delegated (0.5 * 8 = 4), Q3 unanswered (4) -> 92
    assert is_you_decide(YOU_DECIDE_ANSWER.lower()) is True
    s1 = calculate_readiness_score(
        contradictions,
        missing,
        questions,
        {"Q1": "Magic link", "Q2": YOU_DECIDE_ANSWER.lower()},
    )
    assert (s1.baseline, s1.current) == (73, 92)

    # Clamp at 0
    many = [
        Contradiction(id=f"c-{i}", severity="high", quote_a="a", quote_b="b", why="w")
        for i in range(10)
    ]
    assert calculate_readiness_score(many).baseline == 0


# --- lint.py ---


def test_transcript_problem_bounds() -> None:
    assert transcript_problem("  short  ") is not None
    assert transcript_problem("a" * (MIN_TRANSCRIPT_CHARS - 1)) is not None
    assert transcript_problem("a" * MIN_TRANSCRIPT_CHARS) is None
    assert transcript_problem("a" * MAX_TRANSCRIPT_CHARS) is None
    assert transcript_problem("a" * (MAX_TRANSCRIPT_CHARS + 1)) is not None


def test_lint_transcript_happy_path_and_retries() -> None:
    g = _golden()
    good_json = json.dumps(g["lint"])

    # Happy path
    gw = SequenceGateway([good_json])
    lint, _ = lint_transcript(gw, g["transcript"])
    assert len(gw.calls) == 1
    assert [c.id for c in lint.contradictions] == ["c-1", "c-2"]

    # Non-JSON first reply -> retry succeeds
    gw_json_retry = SequenceGateway(["not json at all", good_json])
    lint2, _ = lint_transcript(gw_json_retry, g["transcript"])
    assert len(gw_json_retry.calls) == 2
    assert len(lint2.contradictions) == 2

    # Clean transcript twice -> accepted as clean
    clean = json.dumps({"summary": "Clean spec", "analysis": {}, "missing_decisions": []})
    gw_clean = SequenceGateway([clean, clean])
    lint3, _ = lint_transcript(gw_clean, g["transcript"])
    assert len(gw_clean.calls) == 2
    assert lint3.contradictions == []

    # Dropped quotes twice -> permanent GatewayError
    hallucinated = json.dumps({
        "contradictions": [
            {
                "id": "c-x",
                "severity": "high",
                "quote_a": "totally fabricated quote one",
                "quote_b": "totally fabricated quote two",
                "why": "fake",
            }
        ]
    })
    gw_fail = SequenceGateway([hallucinated, hallucinated])
    with pytest.raises(GatewayError, match="permanent"):
        lint_transcript(gw_fail, g["transcript"])
    assert len(gw_fail.calls) == 2


# --- brief.py ---


def test_gate_from_lint_merge_and_build_brief() -> None:
    g = _golden()
    lint = validate_lint_result(g["lint"], g["transcript"]).validated

    lint_gate = gate_from_lint(lint, max_questions=2)
    assert [q.id for q in lint_gate.questions] == ["Q1", "Q2"]
    assert lint_gate.questions[0].category == "lint"
    assert len(lint_gate.assumptions) == 1
    assert lint_gate.assumptions[0].overridable is False

    from app.schemas.package import Assumption, Question

    second = GateOutcome(
        questions=[Question(id="Q1", text="Second?", category="data_ownership")],
        assumptions=[Assumption(id="A1", text="A?", rationale="r", category="c")],
    )
    merged = merge_gate(lint_gate, second)
    assert [q.id for q in merged.questions] == ["Q1", "Q2", "Q3"]
    assert [a.id for a in merged.assumptions] == ["A1", "A2"]

    brief = build_brief(
        g["transcript"],
        lint,
        {"Q1": "Magic link login", "Q2": YOU_DECIDE_ANSWER},
        max_questions=2,
        change_request="(change_request) Add CSV export",
    )
    assert 'Decided ("How should roommates identify themselves' in brief
    assert "Delegated (" in brief
    assert "Self-correction:" in brief
    assert "Undecided: Currency and rounding" in brief
    assert "## Revision request" in brief
    assert g["transcript"] in brief


# --- enrich.py & build_pack.py ---


def test_mermaid_sanitizers_and_malformed_test_drop() -> None:
    fc = clean_flowchart('```mermaid\nflowchart TD\n  A["Start"] B[""] A --> B\n```')
    assert "```" not in fc
    assert 'B["End"]' in fc
    assert "\n  A --> B" in fc

    er = clean_er_diagram("```mermaid\nerDiagram\n  USER {\n    string[] roles\n  }\n```")
    assert "```" not in er
    assert "string_array roles" in er

    g = _golden()
    gw = FakeGateway(canned={"test_cases": json.dumps(g["test_cases"])})
    cases, _ = run_test_cases(gw, "# Spec")
    assert [c.id for c in cases.test_cases] == ["TC-01"]


def test_enrich_speech_best_effort_vs_rate_limit() -> None:
    g = _golden()
    lint = validate_lint_result(g["lint"], g["transcript"]).validated
    pkg = _empty_package()

    # Permanent error in speech_spec -> warning + fallback markdown; rest skipped too
    gw_err = SequenceGateway([
        GatewayError("bad output"),
        json.dumps(g["test_cases"]),
        json.dumps(g["diagrams"]),
    ])
    enrich_speech(gw_err, "brief", pkg, lint)
    assert pkg.speech is not None
    assert pkg.speech.spec_markdown == master_spec_markdown(pkg.master_spec)
    assert any("speech_spec skipped" in w for w in pkg.validation.warnings)
    assert [c.id for c in pkg.speech.test_cases] == ["TC-01"]
    assert pkg.speech.diagrams is not None

    # Rate limit must propagate so worker retries the job
    gw_rl = SequenceGateway([GatewayRateLimited("429")])
    with pytest.raises(GatewayRateLimited):
        enrich_speech(gw_rl, "brief", _empty_package(), lint)


def test_build_pack_default_and_agents() -> None:
    empty_pack = build_pack("# Spec")
    assert set(empty_pack) == {"antigravity", "cursor", "claude"}
    assert "BDD test cases" not in empty_pack["cursor"]

    tc = TestCase(
        id="TC-01",
        title="Happy",
        given="g",
        when="w",
        then="t",
        related_checklist_item="item",
    )
    diag = Diagrams(flowchart="flowchart TD\n  A --> B", er_diagram="erDiagram\n  T { string id PK }")
    pack = build_pack("# Spec", [tc], diag)
    for text in pack.values():
        assert "## BDD test cases" in text
        assert "## Flowchart" in text
        assert "## Entity relationship diagram" in text


# --- In-memory pipeline & schema backward compatibility ---


def test_inmemory_pipeline_transcript_mode() -> None:
    g = _golden()
    gw = _speech_gateway(g)
    with pytest.raises(NeedsAnswers) as exc_info:
        run_pipeline(gw, "ses_speech1", g["transcript"], input_type="transcript")
    assert exc_info.value.gate.questions[0].category == "lint"

    pkg, trace = run_pipeline(
        _speech_gateway(g),
        "ses_speech1",
        g["transcript"],
        answers=["Magic link", "Minimal backend", "Remainder to payer", "Single user"],
        input_type="transcript",
    )
    assert pkg.validation.schema_ok is True
    assert pkg.validation.openapi_lint_ok is True
    assert pkg.validation.consistency_ok is True
    assert pkg.speech is not None
    assert pkg.speech.readiness_baseline == 69  # 100 - (15 + 8 + 4 + 4)
    assert pkg.speech.spec_markdown.startswith("# Roommate Bill Splitter")
    assert [t.id for t in pkg.speech.test_cases] == ["TC-01"]
    assert pkg.speech.diagrams is not None
    assert "string_array member_names" in pkg.speech.diagrams.er_diagram
    assert set(pkg.speech.build_pack) == {"antigravity", "cursor", "claude"}
    assert {"lint", "speech_spec", "test_cases", "diagrams"} <= set(trace.results)


def test_spec_package_backward_compatible_without_speech() -> None:
    raw = minimal_package()
    assert "speech" not in raw
    pkg = SpecPackage.model_validate(raw)
    assert pkg.speech is None
    roundtrip = SpecPackage.model_validate(pkg.model_dump())
    assert roundtrip.speech is None


# --- FastAPI endpoints (skip automatically when Postgres is down) ---


def test_post_speech_lint_and_transcript_session(db_pool, caplog) -> None:
    from app.main import create_app
    from fastapi.testclient import TestClient

    g = _golden()
    gw = SequenceGateway([json.dumps(g["lint"])], cost_usd=0.0125)
    app = create_app(gateway=gw)
    with TestClient(app) as client:
        # 422 on short transcript
        r_short = client.post("/speech/lint", json={"transcript": "too short"})
        assert r_short.status_code == 422

        # Bearer enforcement when configured
        app.state.settings.api_bearer_token = "secret-tok"
        r_unauth = client.post("/speech/lint", json={"transcript": g["transcript"]})
        assert r_unauth.status_code == 401

        # 200 on golden transcript + daily spend recorded + no raw transcript logged
        caplog.clear()
        r_ok = client.post(
            "/speech/lint",
            json={"transcript": g["transcript"]},
            headers={"Authorization": "Bearer secret-tok"},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["readiness"]["baseline"] == 69
        assert [c["id"] for c in body["lint"]["contradictions"]] == ["c-1", "c-2"]
        assert body["cost_usd"] == 0.0125
        assert g["transcript"][:40] not in caplog.text

        # Daily spend persisted via add_daily_spend()
        from app.storage.repos import SessionsRepo

        spent = client.portal.call(SessionsRepo(app.state.pool).daily_spend)
        assert spent == pytest.approx(0.0125)

        # POST /sessions transcript validation & persistence
        headers = {"Authorization": "Bearer secret-tok", "Idempotency-Key": "k-speech-short"}
        assert client.post(
            "/sessions", json={"idea": "short", "input_type": "transcript"}, headers=headers
        ).status_code == 422

        headers_ok = {"Authorization": "Bearer secret-tok", "Idempotency-Key": "k-speech-ok"}
        r_ses = client.post(
            "/sessions",
            json={"idea": g["transcript"], "input_type": "transcript"},
            headers=headers_ok,
        )
        assert r_ses.status_code == 201
        sid = r_ses.json()["id"]
        assert client.get(f"/sessions/{sid}").json()["input_type"] == "transcript"

        # Default input_type stays 'idea'
        headers_idea = {"Authorization": "Bearer secret-tok", "Idempotency-Key": "k-idea-ok"}
        r_idea = client.post("/sessions", json={"idea": "todo app"}, headers=headers_idea)
        assert r_idea.status_code == 201
        assert client.get(f"/sessions/{r_idea.json()['id']}").json()["input_type"] == "idea"

        # Rate limit & error mapping
        app.state.gateway = SequenceGateway([GatewayRateLimited("429")])
        assert client.post(
            "/speech/lint",
            json={"transcript": g["transcript"]},
            headers={"Authorization": "Bearer secret-tok"},
        ).status_code == 429

        app.state.gateway = SequenceGateway([GatewayError("boom")])
        assert client.post(
            "/speech/lint",
            json={"transcript": g["transcript"]},
            headers={"Authorization": "Bearer secret-tok"},
        ).status_code == 502
