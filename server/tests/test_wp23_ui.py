"""WP23 UI unit tests (no Postgres, no live LLM calls)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from app.gateway.base import GatewayError, GatewayRateLimited
from app.main import create_app
from app.speech.lint import MAX_TRANSCRIPT_CHARS, MIN_TRANSCRIPT_CHARS
from app.speech.readiness import YOU_DECIDE_ANSWER, calculate_readiness_score
from app.speech.schemas import Contradiction, LintQuestion, MissingDecision
from fastapi.testclient import TestClient
from tests.test_speech import SequenceGateway

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"
GOLDEN_PATH = Path(__file__).resolve().parent / "golden" / "speech_golden.json"


class _FakeCursor:
    def __init__(self, handler) -> None:
        self._handler = handler
        self._row: Any = None

    async def __aenter__(self) -> _FakeCursor:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        self._row = self._handler(sql, params)

    async def fetchone(self) -> Any:
        return self._row


class _FakeConn:
    def __init__(self, handler) -> None:
        self._handler = handler

    async def __aenter__(self) -> _FakeConn:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._handler)

    async def commit(self) -> None:
        return None


class _FakePool:
    def __init__(self, handler) -> None:
        self._handler = handler

    def connection(self) -> _FakeConn:
        return _FakeConn(self._handler)


def _node_eval(js_snippet: str) -> Any:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    # Slice pure functions safely without running browser DOM wiring.
    escape_block = app_js[
        app_js.index("function escapeHtml(s)"):app_js.index("function num(n)")
    ]
    wp23_start = app_js.index("const TRANSCRIPT_MIN_CHARS")
    wp23_end = app_js.index("function setInputMode(")
    wp23_block = app_js[wp23_start:wp23_end]
    script = (
        "function num(n) { return Number(n || 0).toLocaleString(); }\n"
        + escape_block
        + "\n"
        + wp23_block
        + "\n"
        + js_snippet
    )
    proc = subprocess.run(
        [node, "-e", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    return json.loads(proc.stdout)


def _build_inmem_client(gateway: Any, query_handler) -> TestClient:
    app = create_app(gateway=gateway)

    @asynccontextmanager
    async def _no_db_lifespan(a):
        from app.security import SlidingWindowRateLimiter
        from app.settings import get_settings

        settings = get_settings()
        a.state.settings = settings
        a.state.rate_limiter = SlidingWindowRateLimiter(30)
        a.state.pool = _FakePool(query_handler)
        a.state.gateway = gateway
        yield

    app.router.lifespan_context = _no_db_lifespan
    return TestClient(app)


def test_wp23_static_markup_and_xss_guards() -> None:
    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    styles = (UI_DIR / "styles.css").read_text(encoding="utf-8")

    # Mode toggle & transcript panel hooks
    for hook in (
        'id="mode-idea-btn"',
        'id="mode-transcript-btn"',
        'id="newspec-idea-panel"',
        'id="newspec-transcript-panel"',
        'id="transcript-input"',
        'id="transcript-char-count"',
        'id="transcript-cue-summary"',
        'id="transcript-highlights"',
        'id="transcript-idem-input"',
        'id="lint-transcript"',
        'id="create-transcript-spec"',
        'id="lint-error"',
        'id="transcript-lint-results"',
    ):
        assert hook in index_html, f"missing {hook} in index.html"

    # Existing Idea flow IDs remain untouched
    for hook in ('id="idea-input"', 'id="idem-input"', 'id="create-spec"', 'id="questions-box"'):
        assert hook in index_html

    # Transcript bounds match server lint.py constants
    assert f"TRANSCRIPT_MIN_CHARS = {MIN_TRANSCRIPT_CHARS}" in app_js
    assert f"TRANSCRIPT_MAX_CHARS = {MAX_TRANSCRIPT_CHARS}" in app_js
    assert f'YOU_DECIDE_ANSWER = "{YOU_DECIDE_ANSWER}"' in app_js

    # Mermaid strict security + CDN URL + fallback <pre><code>
    assert 'securityLevel: "strict"' in app_js
    assert "htmlLabels: false" in app_js
    assert "https://cdn.jsdelivr.net/npm/mermaid@" in app_js
    assert 'domEl("pre", { class: "snippet" }, domEl("code", {}, source || ""))' in app_js
    assert "sanitizeMermaidSvg" in app_js

    # Build-pack agents and Copy action
    assert '["antigravity", "cursor", "claude"]' in app_js
    assert "data-buildpack-copy" in app_js
    assert "data-you-decide" in app_js
    assert 'input_type: "transcript"' in app_js
    assert "Last-Event-ID" in app_js
    assert 'data.payload.to === "awaiting_user"' in app_js

    # Preserve WP9 global escapeHtml guard
    assert "function escapeHtml" in app_js
    assert re.findall(r"innerHTML\s*=", app_js)
    for line in app_js.splitlines():
        if "innerHTML" in line and "${" in line:
            assert "escapeHtml(" in line or "escapeHtml" in app_js[max(0, app_js.find(line) - 400):], line

    # WP23 speech-to-spec section AND blocking questions use zero innerHTML assignments/reads
    wp23_block = app_js[
        app_js.index("/* ---------- speech-to-spec"):app_js.index("/* ---------- new spec ---------- */")
    ]
    wp23_code = "\n".join(
        line for line in wp23_block.splitlines() if not line.strip().startswith(("/*", "//"))
    )
    assert "innerHTML" not in wp23_code
    bq_block = app_js[
        app_js.index("function loadBlockingQuestions"):app_js.index("function listenEvents")
    ]
    assert "innerHTML" not in bq_block

    # CSS includes WP23 classes
    for cls in (
        ".mode-toggle",
        ".hl-constraint",
        ".hl-correction",
        ".quote-callout",
        ".bdd-grid",
        ".buildpack-tabs",
    ):
        assert cls in styles


def test_wp23_js_helpers_xss_and_readiness_parity() -> None:
    xss = '<img src=x onerror=alert(1)> actually wait no login <script>alert("x")</script>'
    from app.speech.validate import validate_lint_result

    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    validated_golden = validate_lint_result(golden["lint"], golden["transcript"]).validated.model_dump()

    contradictions = [
        Contradiction(id="c-1", severity="high", quote_a="a", quote_b="b", why="w"),
        Contradiction(id="c-2", severity="medium", quote_a="c", quote_b="d", why="w"),
    ]
    missing = [MissingDecision(id="md-1", topic="t", why_it_matters="w")]
    questions = [
        LintQuestion(id="q-1", question="q1", relates_to=["c-1"], options=["x", "y"]),
        LintQuestion(id="q-2", question="q2", relates_to=["c-2"], options=["x", "y"]),
        LintQuestion(id="q-3", question="q3", relates_to=["md-1"], options=["x", "y"]),
    ]
    answers = {"q-1": "Use magic link", "q-2": YOU_DECIDE_ANSWER}
    py_score = calculate_readiness_score(contradictions, missing, questions, answers)

    lint_obj = {
        "contradictions": [c.model_dump() for c in contradictions],
        "missing_decisions": [m.model_dump() for m in missing],
        "questions": [q.model_dump() for q in questions],
    }

    js = f"""
    const out = {{
      escaped: escapeHtml({json.dumps(xss)}),
      hl: highlightTranscriptSegments({json.dumps(xss)}),
      len0: transcriptLengthStatus("   "),
      len79: transcriptLengthStatus("a".repeat({MIN_TRANSCRIPT_CHARS - 1})),
      len80: transcriptLengthStatus("a".repeat({MIN_TRANSCRIPT_CHARS})),
      lenMax: transcriptLengthStatus("a".repeat({MAX_TRANSCRIPT_CHARS})),
      lenOver: transcriptLengthStatus("a".repeat({MAX_TRANSCRIPT_CHARS + 1})),
      ydTrue: isYouDecideAnswer({json.dumps(YOU_DECIDE_ANSWER.lower())}),
      ydFalse: isYouDecideAnswer("custom answer"),
      score: calculateReadinessClient({json.dumps(lint_obj)}, {json.dumps(answers)}),
      goldenBase: calculateReadinessClient({json.dumps(validated_golden)}, {{}}),
      err401: lintErrorMessage(401, ""),
      err422: lintErrorMessage(422, "too short"),
      err429: lintErrorMessage(429, ""),
      err502: lintErrorMessage(502, "bad gateway"),
      errNet: lintErrorMessage(0, "Failed to fetch"),
    }};
    console.log(JSON.stringify(out));
    """
    res = _node_eval(js)

    # XSS escaping preserves text literally with entities, never raw tags
    assert "<script>" not in res["escaped"] and "<img" not in res["escaped"]
    assert "&lt;script&gt;" in res["escaped"] and "&lt;img" in res["escaped"]

    # Highlighting segments reassemble to exact input string with cue counts
    assert "".join(s["text"] for s in res["hl"]["segments"]) == xss
    assert res["hl"]["constraints"] >= 1
    assert res["hl"]["corrections"] >= 1

    # Length bounds match lint.py
    assert res["len0"]["ok"] is False
    assert res["len79"]["ok"] is False
    assert res["len80"]["ok"] is True
    assert res["lenMax"]["ok"] is True
    assert res["lenOver"]["ok"] is False

    # Readiness formula matches Python readiness.py exactly
    assert res["ydTrue"] is True and res["ydFalse"] is False
    assert res["score"]["baseline"] == py_score.baseline
    assert res["score"]["current"] == py_score.current
    assert res["goldenBase"]["baseline"] == 69

    # Error messages cover all UI error states
    assert "401" in res["err401"] and "Bearer" in res["err401"]
    assert "422" in res["err422"] and "too short" in res["err422"]
    assert "429" in res["err429"]
    assert "502" in res["err502"] and "bad gateway" in res["err502"]
    assert "Failed to fetch" in res["errNet"]


def test_wp23_session_detail_payload_compat_inmem() -> None:
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    base_pkg = {
        "master_spec": {"summary": "Idea spec", "features": []},
        "assumptions": [],
        "sub_specs": {},
        "contract": {},
        "validation": {},
    }
    speech_pkg = {
        **base_pkg,
        "speech": {
            "lint": golden["lint"],
            "readiness_baseline": 69,
            "spec_markdown": "# Spec",
            "answer_conflicts": [],
            "test_cases": [golden["test_cases"]["test_cases"][0]],
            "diagrams": golden["diagrams"],
            "build_pack": {"antigravity": "# A", "cursor": "# C", "claude": "# CL"},
        },
    }
    packages = {"ses_idea": base_pkg, "ses_speech": speech_pkg}

    def handler(sql: str, params: tuple[Any, ...]):
        sid = params[0]
        if "FROM sessions" in sql:
            return ("ready", 1) if sid in packages else None
        if "FROM versions" in sql:
            return (packages[sid],) if sid in packages else None
        return None

    with _build_inmem_client(SequenceGateway([]), handler) as client:
        r_null = client.get("/ui/api/sessions/ses_idea")
        assert r_null.status_code == 200
        assert r_null.json()["speech"] is None

        r_sp = client.get("/ui/api/sessions/ses_speech")
        assert r_sp.status_code == 200
        sp = r_sp.json()["speech"]
        assert sp["readiness_baseline"] == 69
        assert sp["test_cases"][0]["id"] == "TC-01"
        assert set(sp["build_pack"]) == {"antigravity", "cursor", "claude"}
        assert "flowchart" in sp["diagrams"] and "er_diagram" in sp["diagrams"]


def test_wp23_speech_lint_error_handling_inmem() -> None:
    def handler(sql: str, params: tuple[Any, ...]):
        if "FROM daily_spend" in sql:
            return (0.0,)
        return None

    gw = SequenceGateway([GatewayRateLimited("429"), GatewayError("model down")])
    with _build_inmem_client(gw, handler) as client:
        assert client.post("/speech/lint", json={"transcript": "short"}).status_code == 422

        client.app.state.settings.api_bearer_token = "tok-23"
        try:
            assert client.post("/speech/lint", json={"transcript": "a" * 100}).status_code == 401
            r_429 = client.post(
                "/speech/lint",
                json={"transcript": "a" * 100},
                headers={"Authorization": "Bearer tok-23"},
            )
            assert r_429.status_code == 429
            r_502 = client.post(
                "/speech/lint",
                json={"transcript": "a" * 100},
                headers={"Authorization": "Bearer tok-23"},
            )
            assert r_502.status_code == 502
        finally:
            client.app.state.settings.api_bearer_token = ""
