"""WP27 tests: /mcp host allowlist normalization, / and /ui redirects, BYOK UI/API polish."""
from __future__ import annotations

import json
import subprocess
import uuid
from pathlib import Path

import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from tests.test_speech import SequenceGateway

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


@pytest.mark.parametrize(
    "allowed_hosts_env",
    [
        "spectrim1010.vercel.app",
        '"https://spectrim1010.vercel.app/"',
    ],
)
def test_mcp_host_allowlist_normalized_and_port_variants(monkeypatch, allowed_hosts_env):
    monkeypatch.setenv("ALLOWED_HOSTS", allowed_hosts_env)
    monkeypatch.setenv("ALLOWED_ORIGINS", '"https://spectrim1010.vercel.app/"')
    app = create_app(gateway=SequenceGateway([]))
    with TestClient(app) as client:
        for host in ("spectrim1010.vercel.app", "spectrim1010.vercel.app:443"):
            resp = client.post(
                "/mcp",
                headers={
                    "Host": host,
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "wp27-test", "version": "0.1"},
                    },
                },
            )
            assert resp.status_code == 200, f"Host={host} returned {resp.status_code}: {resp.text}"
            assert "query-optimizer" in resp.text


def test_mcp_vercel_env_auto_allows_prod_and_preview_hosts(monkeypatch):
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_PROJECT_PRODUCTION_URL", "spectrim1010.vercel.app")
    monkeypatch.setenv("VERCEL_URL", "query-opt-preview-123.vercel.app")
    app = create_app(gateway=SequenceGateway([]))
    with TestClient(app) as client:
        for host in (
            "spectrim1010.vercel.app",
            "spectrim1010.vercel.app:443",
            "query-opt-preview-123.vercel.app",
        ):
            resp = client.post(
                "/mcp",
                headers={
                    "Host": host,
                    "Accept": "application/json, text/event-stream",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "wp27-vercel", "version": "0.1"},
                    },
                },
            )
            assert resp.status_code == 200, f"Host={host} returned {resp.status_code}: {resp.text}"


def test_root_and_ui_redirects_and_cache_bust(app_client):
    client, _ = app_client
    for path in ("/", "/ui"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 307
        assert r.headers.get("location") == "/ui/"

    ui_resp = client.get("/ui/")
    assert ui_resp.status_code == 200
    assert "text/html" in ui_resp.headers.get("content-type", "")
    assert "styles.css?v=wp32" in ui_resp.text
    assert "app.js?v=wp32" in ui_resp.text
    assert "no-cache" in ui_resp.headers.get("cache-control", "")


def test_byok_ask_and_insights_without_bearer_token(app_client, monkeypatch):
    client, _ = app_client
    settings = client.app.state.settings
    orig_mode = settings.auth_mode
    orig_allow = settings.allow_server_key
    orig_token = settings.api_bearer_token
    orig_gw = client.app.state.gateway

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    settings.auth_mode = "byok"
    settings.allow_server_key = False
    settings.api_bearer_token = "server-secret-not-sent-by-ui"
    client.app.state.insights_cache = {}
    client.app.state.gateway = SequenceGateway([
        "Prompt tokens are 0 because no proxy traffic was recorded yet.",
        json.dumps({
            "title": "Tenant traffic",
            "insight": "Summary for tenant.",
            "highlights": ["Clean"],
        }),
    ])

    byok_key = f"AIzaWp27Byok-{uuid.uuid4().hex[:8]}"
    try:
        # Missing key -> 401
        assert client.post("/ui/api/ask", json={"question": "summary", "range": "24h"}).status_code == 401
        assert client.get("/ui/api/insights?range=24h").status_code == 401

        # With x-provider-api-key and NO Bearer token -> 200
        ask = client.post(
            "/ui/api/ask",
            headers={"x-provider-api-key": byok_key},
            json={"question": "summary", "range": "24h"},
        )
        assert ask.status_code == 200
        assert ask.json()["source"] == "llm"

        ins = client.get(
            "/ui/api/insights?range=24h",
            headers={"x-provider-api-key": byok_key},
        )
        assert ins.status_code == 200
        ins_json = ins.json()
        assert ins_json["source"] == "deterministic_fallback"
        assert ins_json["note"] == "No proxy traffic yet — deterministic summary."
        assert "No LLM API key configured" not in ins_json["note"]
    finally:
        settings.auth_mode = orig_mode
        settings.allow_server_key = orig_allow
        settings.api_bearer_token = orig_token
        client.app.state.gateway = orig_gw
        client.app.state.insights_cache = {}


def test_wp27_ui_byok_polish_and_js_syntax():
    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert 'id="token-row"' in index_html
    assert "styles.css?v=wp32" in index_html
    assert "app.js?v=wp32" in index_html

    assert 'state.authMode === "byok"' in app_js
    assert "clearError()" in app_js
    assert "save a valid Bearer token first" not in app_js

    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
