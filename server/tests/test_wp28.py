"""WP28 tests: in-browser Try it playground UI, ?v=wp28 cache-bust, and key-free /v1/optimize."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


@pytest.fixture()
def wp28_client(fake_gateway, db_pool):
    from app.main import create_app
    from fastapi.testclient import TestClient

    app = create_app(gateway=fake_gateway)
    with TestClient(app) as c:
        yield c


def test_wp28_ui_playground_served(wp28_client) -> None:
    resp = wp28_client.get("/ui/")
    assert resp.status_code == 200
    assert "styles.css?v=wp29" in resp.text
    assert "app.js?v=wp29" in resp.text
    assert 'data-page="playground"' in resp.text
    assert 'id="page-playground"' in resp.text
    assert 'id="pg-optimize-btn"' in resp.text
    assert 'id="pg-live-btn"' in resp.text
    assert 'id="fill-sample-idea"' in resp.text


def test_wp28_js_syntax_and_playground_hooks() -> None:
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    assert "runPlaygroundOptimize" in app_js
    assert "runPlaygroundLive" in app_js
    assert "renderSpecificationTab" in app_js
    assert "renderMarkdownToDom" in app_js
    assert "downloadMarkdownBlob" in app_js
    assert "gemini/gemini-3.5-flash-lite" in app_js
    assert "gemini/gemini-2.5-flash" not in app_js
    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_wp28_to_markdown_speech_and_master_spec() -> None:
    from app.exports import to_markdown

    speech_pkg = {
        "session_id": "ses_abc123",
        "version": 1,
        "master_spec": {
            "summary": "Short summary",
            "user_flows": ["Flow A"],
            "features": [{"id": "F1", "title": "Feat", "acceptance": ["works"]}],
            "non_functional": ["Fast"],
        },
        "speech": {
            "spec_markdown": "# Engineering Specification\n\n## Overview\nFull 12-section body.\n",
            "test_cases": [
                {
                    "id": "TC-01",
                    "title": "Happy path",
                    "given": "user on home",
                    "when": "clicks submit",
                    "then": "saved",
                    "related_checklist_item": "save item",
                }
            ],
            "diagrams": {
                "flowchart": "flowchart TD\n  A[\"Start\"] --> B[\"End\"]",
                "er_diagram": "erDiagram\n  ITEM {\n    string id PK\n  }",
            },
        },
    }
    md_speech = to_markdown(speech_pkg)
    assert "## Overview" in md_speech
    assert "## BDD test cases" in md_speech
    assert "### TC-01: Happy path" in md_speech
    assert "## Flowchart" in md_speech
    assert "## Entity relationship diagram" in md_speech

    idea_pkg = {
        "session_id": "ses_idea1",
        "version": 1,
        "master_spec": speech_pkg["master_spec"],
        "assumptions": [],
        "contract": {"version": 1, "entities": [], "openapi": {"paths": {}}},
    }
    md_idea = to_markdown(idea_pkg)
    assert "## User flows" in md_idea
    assert "- Flow A" in md_idea
    assert "## Non-functional requirements" in md_idea
    assert "- Fast" in md_idea


def test_wp28_models_yaml_single_model_speech_tokens() -> None:
    from app.gateway.config import load_models_config

    cfg = load_models_config(active="single_model")
    assert cfg.for_stage("speech_spec").max_tokens == 8192
    assert cfg.for_stage("test_cases").max_tokens == 8192
    assert cfg.for_stage("diagrams").max_tokens == 4096
    assert cfg.for_stage("lint").max_tokens == 4096


@pytest.mark.usefixtures("db_pool")
def test_wp28_serverless_events_reads_byok_headers_without_ephemeral_keys(
    monkeypatch, fake_gateway, db_pool
) -> None:
    from app.main import create_app
    from app.settings import Settings
    from fastapi.testclient import TestClient

    captured: list[tuple[str, str | None, str | None]] = []

    async def fake_run_pipeline(pctx, session_id: str) -> str:
        gw = pctx.gateway
        captured.append((session_id, getattr(gw, "_api_key", None), getattr(gw, "_model_override", None)))
        return "ready"

    monkeypatch.setattr("app.main.run_pipeline_job", fake_run_pipeline)
    settings = Settings(
        database_url="postgresql://app:app@localhost:5432/qo",
        auth_mode="byok",
        allow_server_key=False,
        serverless_pipeline=True,
    )
    app = create_app(settings=settings, gateway=fake_gateway)
    with TestClient(app) as client:
        r = client.post(
            "/sessions",
            json={"idea": "Build a simple note-taking app with tags."},
            headers={
                "Idempotency-Key": "wp28-serverless-byok-1",
                "x-provider-api-key": "gsk_test_ephemeral_fallback_key",
            },
        )
        assert r.status_code == 201
        sid = r.json()["id"]
        # Simulate cross-instance request where ephemeral_keys has no entry for sid
        app.state.ephemeral_keys.clear()
        ev = client.get(
            f"/sessions/{sid}/events",
            headers={
                "x-provider-api-key": "gsk_test_ephemeral_fallback_key",
                "x-model-override": "groq/openai/gpt-oss-20b",
            },
        )
        assert ev.status_code == 200
    assert captured == [(sid, "gsk_test_ephemeral_fallback_key", "groq/openai/gpt-oss-20b")]


def test_wp28_optimize_key_free(wp28_client) -> None:
    tool_call = {"id": "c1", "type": "function", "function": {"name": "ci", "arguments": "{}"}}
    log_text = "\n".join([f"INFO line {i}" for i in range(60)] + ["ERROR test failed"])
    r = wp28_client.post(
        "/v1/optimize",
        json={
            "messages": [
                {"role": "system", "content": "Concise DevOps helper."},
                {"role": "user", "content": "Check CI log."},
                {"role": "assistant", "content": None, "tool_calls": [tool_call]},
                {"role": "tool", "tool_call_id": "c1", "content": log_text},
                {"role": "user", "content": "Why did CI fail?"},
            ]
        },
        headers={"x-optimizer-mode": "balanced"},
    )
    assert r.status_code == 200
    body = r.json()
    assert "request" in body and "reports" in body
    assert any(rep.get("pass") == "P4" and rep.get("changed") for rep in body["reports"])
