"""WP26: BYOK tenant isolation, security/redaction, in-app /mcp, serverless SSE, and UI polish tests.

All tests use FakeGateway / mocked litellm only (zero live LLM calls, never read .env).
"""
from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path
from unittest.mock import patch

from app.gateway.config import GatewayConfig, StageModelCfg
from app.gateway.litellm_gateway import LiteLLMGateway
from app.gateway.proxy_gateway import raw_completion
from app.security import derive_tenant_id, redact_headers, redact_secrets

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


def _mock_oai_resp(content: str = "ok", prompt_tokens: int = 12, completion_tokens: int = 4) -> dict:
    return {
        "id": "chatcmpl-wp26",
        "object": "chat.completion",
        "model": "gemini/gemini-3.5-flash-lite",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
    }


def test_derive_tenant_id_and_redaction():
    t1 = derive_tenant_id("AIzaFakeKeyOne123456", salt="test-salt")
    t2 = derive_tenant_id("AIzaFakeKeyTwo654321", salt="test-salt")
    t1_again = derive_tenant_id("AIzaFakeKeyOne123456", salt="test-salt")
    assert t1 == t1_again
    assert t1 != t2
    assert t1.startswith("tnt_")
    assert "AIza" not in t1

    scrubbed = redact_secrets(
        "err AIzaSyTestKey123 sk-proj-abc123 gsk_xyz987 sk-ant-api03-secret Bearer mytok"
    )
    for secret in ("AIzaSyTestKey123", "sk-proj-abc123", "gsk_xyz987", "sk-ant-api03-secret", "mytok"):
        assert secret not in scrubbed

    hdrs = redact_headers({
        "Authorization": "Bearer sk-secret",
        "x-api-key": "sk-ant-123",
        "x-provider-api-key": "AIza123",
        "Content-Type": "application/json",
    })
    assert hdrs["Authorization"] == "[REDACTED]"
    assert hdrs["x-api-key"] == "[REDACTED]"
    assert hdrs["x-provider-api-key"] == "[REDACTED]"
    assert hdrs["Content-Type"] == "application/json"


def test_gateway_per_call_api_key_no_env_mutation():
    cfg = GatewayConfig(
        default=StageModelCfg(model="gemini/gemini-3.5-flash-lite", max_tokens=64),
        stages={"classifier": StageModelCfg(model="gemini/gemini-3.5-flash-lite", max_tokens=64)},
    )
    gw = LiteLLMGateway(cfg, max_retries=0)
    seen_kwargs: list[dict] = []
    env_before = dict(os.environ)

    class _FakeResp:
        model = "gemini/gemini-3.5-flash-lite"
        choices = [type("C", (), {"message": type("M", (), {"content": "pong"})()})()]
        usage = type("U", (), {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6})()

    def _fake_completion(**kwargs):
        seen_kwargs.append(kwargs)
        return _FakeResp()

    with patch("app.gateway.litellm_gateway.litellm.completion", side_effect=_fake_completion):
        res = gw.complete(
            "classifier",
            [{"role": "user", "content": "ping"}],
            api_key="AIzaPerCallTestKey",
            model_override="gemini/gemini-3.5-flash-lite",
        )
    assert res.text == "pong"
    assert seen_kwargs[0]["api_key"] == "AIzaPerCallTestKey"
    assert dict(os.environ) == env_before

    seen_proxy: list[dict] = []

    def _fake_proxy(**kwargs):
        seen_proxy.append(kwargs)
        return _mock_oai_resp()

    with patch("app.gateway.proxy_gateway.litellm.completion", side_effect=_fake_proxy):
        raw_completion({"model": "gemini/gemini-3.5-flash-lite", "messages": []}, api_key="sk-proxy-test")
    assert seen_proxy[0]["api_key"] == "sk-proxy-test"
    assert dict(os.environ) == env_before


def test_byok_strict_auth_and_key_verify(app_client):
    client, _ = app_client
    settings = client.app.state.settings
    orig_mode = settings.auth_mode
    orig_allow = settings.allow_server_key
    settings.auth_mode = "byok"
    settings.allow_server_key = False
    try:
        # Unauthenticated live LLM routes return 401 with hint
        msg_body = {
            "model": "gemini/gemini-3.5-flash-lite",
            "messages": [{"role": "user", "content": "hi"}],
        }
        for method, path, body in [
            ("POST", "/v1/chat/completions", msg_body),
            ("POST", "/v1/messages", msg_body),
            ("POST", "/sessions", {"idea": "test app"}),
            ("POST", "/speech/lint", {"transcript": "x " * 60}),
            ("POST", "/ui/api/ask", {"question": "cache hits?", "range": "24h"}),
            ("GET", "/ui/api/insights?range=24h", None),
        ]:
            hdrs = {"Idempotency-Key": f"k-{uuid.uuid4()}"} if path == "/sessions" else {}
            r = client.request(method, path, json=body, headers=hdrs)
            assert r.status_code == 401, f"expected 401 for {method} {path}, got {r.status_code}"
            assert "hint" in r.json().get("detail", {})

        # Non-LLM routes still work without a key
        assert client.get("/healthz").status_code == 200
        opt = client.post("/v1/optimize", json={"messages": [{"role": "user", "content": "hello"}]})
        assert opt.status_code == 200

        # Invalid x-model prefix rejected with 422
        bad_model = client.post(
            "/v1/keys/verify",
            headers={"x-provider-api-key": "AIzaGoodKey123", "x-model": "evil/bad-model"},
        )
        assert bad_model.status_code == 422

        # Valid /v1/keys/verify never echoes raw key
        ok = client.post(
            "/v1/keys/verify",
            headers={
                "x-provider-api-key": "AIzaSecretVerifyKey999",
                "x-model": "gemini/gemini-3.5-flash-lite",
            },
        )
        assert ok.status_code == 200
        data = ok.json()
        assert data["ok"] is True
        assert data["tenant_id"].startswith("tnt_")
        assert "AIzaSecretVerifyKey999" not in ok.text
    finally:
        settings.auth_mode = orig_mode
        settings.allow_server_key = orig_allow


def test_cross_tenant_isolation_proxy_sessions_and_insights(app_client):
    client, _ = app_client
    key_a = f"AIzaTenantAlpha-{uuid.uuid4().hex[:8]}"
    key_b = f"AIzaTenantBeta-{uuid.uuid4().hex[:8]}"
    model = f"gemini/m-wp26-{uuid.uuid4().hex[:8]}"
    prompt_body = {"model": model, "messages": [{"role": "user", "content": "identical prompt"}]}

    calls: list[str | None] = []

    def _fake_proxy(payload, *, api_key=None):
        calls.append(api_key)
        return _mock_oai_resp(content=f"reply-for-{api_key}", prompt_tokens=20, completion_tokens=5)

    with patch("app.gateway.proxy_gateway.raw_completion", side_effect=_fake_proxy):
        r1 = client.post("/v1/chat/completions", json=prompt_body, headers={"x-provider-api-key": key_a})
        assert r1.status_code == 200
        assert r1.json().get("cache_hit") is not True

        # Same tenant hits P9 cache
        r2 = client.post("/v1/chat/completions", json=prompt_body, headers={"x-provider-api-key": key_a})
        assert r2.status_code == 200
        assert r2.json().get("cache_hit") is True

        # Distinct tenant MUST NOT get tenant A's P9 cache hit
        r3 = client.post("/v1/chat/completions", json=prompt_body, headers={"x-provider-api-key": key_b})
        assert r3.status_code == 200
        assert r3.json().get("cache_hit") is not True

    assert calls == [key_a, key_b]

    # /ui/api/summary & /stats isolated per tenant
    sum_a = client.get("/ui/api/summary?range=24h", headers={"x-provider-api-key": key_a}).json()
    sum_b = client.get("/ui/api/summary?range=24h", headers={"x-provider-api-key": key_b}).json()
    assert sum_a["requests"] == 2
    assert sum_a["cache_hits"] == 1
    assert sum_b["requests"] == 1
    assert sum_b["cache_hits"] == 0

    # Reconciliation invariant: P9 + passes + residual == total saved
    assert (
        sum_a["cache_hit_tokens_saved_est"]
        + sum_a["pass_tokens_saved_est"]
        + sum_a["residual_tokens_delta_est"]
        == sum_a["tokens_saved_est"]
    )

    # /sessions isolated per tenant
    s_a = client.post(
        "/sessions",
        json={"idea": "Tenant A private app"},
        headers={"Idempotency-Key": f"idem-a-{uuid.uuid4()}", "x-provider-api-key": key_a},
    )
    assert s_a.status_code == 201
    sid_a = s_a.json()["id"]

    assert client.get(f"/sessions/{sid_a}", headers={"x-provider-api-key": key_a}).status_code == 200
    assert client.get(f"/sessions/{sid_a}", headers={"x-provider-api-key": key_b}).status_code == 404
    list_b = client.get("/sessions", headers={"x-provider-api-key": key_b}).json()["sessions"]
    assert all(s["id"] != sid_a for s in list_b)

    # insights_cache isolated per tenant
    client.app.state.insights_cache = {}
    ins_a1 = client.get("/ui/api/insights?range=24h", headers={"x-provider-api-key": key_a}).json()
    ins_b1 = client.get("/ui/api/insights?range=24h", headers={"x-provider-api-key": key_b}).json()
    assert ins_a1["cached"] is False
    assert ins_b1["cached"] is False
    ins_a2 = client.get("/ui/api/insights?range=24h", headers={"x-provider-api-key": key_a}).json()
    assert ins_a2["cached"] is True


def test_mcp_streamable_http_mounted_without_shadowing_healthz(app_client):
    client, _ = app_client
    assert client.get("/healthz").text == "OK"

    hdrs = {"Accept": "application/json, text/event-stream"}
    init_resp = client.post(
        "/mcp",
        headers=hdrs,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "wp26-test", "version": "0.1"},
            },
        },
    )
    assert init_resp.status_code == 200
    assert "query-optimizer" in init_resp.text

    tools_resp = client.post(
        "/mcp",
        headers=hdrs,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    assert tools_resp.status_code == 200
    assert "create_spec" in tools_resp.text
    assert "savings_report" in tools_resp.text


def test_serverless_sse_drives_session_to_ready(app_client):
    client, _ = app_client
    settings = client.app.state.settings
    orig_serverless = settings.serverless_pipeline
    settings.serverless_pipeline = True
    try:
        r = client.post(
            "/sessions",
            json={"idea": "Serverless habit tracker"},
            headers={"Idempotency-Key": f"srv-{uuid.uuid4()}"},
        )
        assert r.status_code == 201
        sid = r.json()["id"]

        with client.stream("GET", f"/sessions/{sid}/events") as stream:
            assert stream.status_code == 200
            body = "".join(stream.iter_text())
        assert ": heartbeat" in body
        assert "version_created" in body or "state_changed" in body

        s = client.get(f"/sessions/{sid}").json()
        assert s["status"] in ("awaiting_user", "ready")
    finally:
        settings.serverless_pipeline = orig_serverless


def test_wp26_ui_hooks_cache_bust_and_js_syntax(app_client):
    client, _ = app_client
    idx_resp = client.get("/ui/index.html")
    assert idx_resp.status_code == 200
    assert "no-cache" in idx_resp.headers.get("cache-control", "")

    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "styles.css?v=wp26" in index_html
    assert "app.js?v=wp26" in index_html
    for hook in ("byok-btn", "byok-popover", "byok-model", "byok-key-input", "byok-test", "byok-clear"):
        assert hook in index_html
    assert "deterministic · cached" in app_js
    assert "Tokenizer/residual:" in app_js
    assert "nonZeroIndices.length <= 2" in app_js
    assert "Math.min(99, Math.max(1," in app_js

    # Verify JS syntax cleanly
    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr

    # Verify BYOK section uses zero innerHTML
    byok_section = app_js[app_js.index("function syncByokBadge()"):]
    assert "innerHTML" not in byok_section

    # Verify Neon connect_kwargs helper
    from app.storage.db import connect_kwargs

    pooler_dsn = "postgresql://u:p@ep-cool-pooler.us-east-2.aws.neon.tech/neondb"
    assert connect_kwargs(pooler_dsn)["prepare_threshold"] is None
    assert connect_kwargs("postgresql://u:p@localhost:5433/qo")["connect_timeout"] == 10
