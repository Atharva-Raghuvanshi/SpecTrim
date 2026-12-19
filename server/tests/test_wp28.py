"""WP28 tests: in-browser Try it playground UI, ?v=wp28 cache-bust, and key-free /v1/optimize."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures("db_pool")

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
    assert "styles.css?v=wp28" in resp.text
    assert "app.js?v=wp28" in resp.text
    assert 'data-page="playground"' in resp.text
    assert 'id="page-playground"' in resp.text
    assert 'id="pg-optimize-btn"' in resp.text
    assert 'id="pg-live-btn"' in resp.text
    assert 'id="fill-sample-idea"' in resp.text


def test_wp28_js_syntax_and_playground_hooks() -> None:
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    assert "runPlaygroundOptimize" in app_js
    assert "runPlaygroundLive" in app_js
    assert "gemini/gemini-3.5-flash-lite" in app_js
    assert "gemini/gemini-2.5-flash" not in app_js
    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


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
