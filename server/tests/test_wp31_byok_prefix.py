"""WP31/WP32 tests: AQ. & AIza Gemini prefix support, unknown rejection, and error redaction."""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

from app.optimizer.router import build_proxy_router
from app.security import (
    AUTH_REJECTED_MSG,
    UNKNOWN_KEY_FORMAT_MSG,
    friendly_upstream_error,
    is_known_api_key_prefix,
    redact_secrets,
)
from app.settings import Settings
from fastapi import FastAPI
from fastapi.testclient import TestClient

UI_DIR = Path(__file__).resolve().parents[1] / "app" / "ui"


class AuthenticationError(RuntimeError):
    """Test double matching litellm.AuthenticationError naming."""


def test_is_known_api_key_prefix() -> None:
    assert is_known_api_key_prefix("AQ.Ab8RN6FakeGeminiKey") is True
    assert is_known_api_key_prefix("AIzaSyFakeKey123") is True
    assert is_known_api_key_prefix("gsk_FakeGroqKey123") is True
    assert is_known_api_key_prefix("sk-ant-FakeAnthropic123") is True
    assert is_known_api_key_prefix("sk-FakeOpenAI123") is True
    assert is_known_api_key_prefix("random_token") is False
    assert is_known_api_key_prefix("xyz_12345") is False


def test_redact_secrets_and_friendly_auth_error() -> None:
    raw = (
        "litellm.AuthenticationError: OpenAIException - "
        "Incorrect API key provided: AQ.Ab8RN****1234. "
        "Other: AQ.FullToken.Part_2 AIzaTest_999 gsk_abc123 sk-proj-xyz"
    )
    scrubbed = redact_secrets(raw)
    assert "AQ.Ab8RN" not in scrubbed
    assert "AQ.FullToken" not in scrubbed
    assert "AIzaTest_999" not in scrubbed
    assert "gsk_abc123" not in scrubbed
    assert "sk-proj-xyz" not in scrubbed
    assert "[REDACTED]" in scrubbed

    exc = AuthenticationError(
        "litellm.AuthenticationError: Incorrect API key provided: AQ.Ab8RN****xyz"
    )
    friendly = friendly_upstream_error(exc)
    assert friendly == AUTH_REJECTED_MSG
    assert "AQ." not in friendly
    assert "OpenAIException" not in friendly


def test_proxy_rejects_unknown_key_prefix_without_calling_provider() -> None:
    app = FastAPI()
    app.state.settings = Settings(
        database_url="postgresql://app:app@localhost:5432/qo",
        auth_mode="byok",
        allow_server_key=False,
    )
    app.state.pool = object()
    app.include_router(build_proxy_router(app))

    with patch("app.gateway.proxy_gateway.raw_completion") as mock_call:
        with TestClient(app) as client:
            resp = client.post(
                "/v1/chat/completions",
                json={
                    "model": "openai/gpt-4o-mini",
                    "messages": [{"role": "user", "content": "hello"}],
                },
                headers={"x-provider-api-key": "unknown_prefix_token_123"},
            )
    assert resp.status_code == 400
    body = resp.json()
    assert body["error"]["type"] == "invalid_api_key_format"
    assert body["error"]["message"] == UNKNOWN_KEY_FORMAT_MSG
    assert "AQ. / AIza..." in UNKNOWN_KEY_FORMAT_MSG
    assert "unknown_prefix_token_123" not in resp.text
    mock_call.assert_not_called()


def test_proxy_accepts_aq_gemini_prefix_and_calls_native_path() -> None:
    import litellm

    model, provider, _key, api_base = litellm.get_llm_provider("gemini/gemini-3.5-flash-lite")
    assert provider == "gemini"
    assert model == "gemini-3.5-flash-lite"
    assert not (api_base and "/v1beta/openai" in api_base)

    # Confirm AQ. key is accepted by /v1/chat/completions validation (not 400)
    app = FastAPI()
    app.state.settings = Settings(
        database_url="postgresql://app:app@localhost:5432/qo",
        auth_mode="byok",
        allow_server_key=False,
    )
    app.state.pool = object()
    app.include_router(build_proxy_router(app))

    with patch("app.gateway.proxy_gateway.raw_completion") as mock_call:
        mock_call.side_effect = AuthenticationError("Incorrect API key provided: AQ.TestSecret123")
        with TestClient(app) as client:
            resp = client.post(
                "/v1/chat/completions",
                json={
                    "model": "gemini/gemini-3.5-flash-lite",
                    "messages": [{"role": "user", "content": "ping"}],
                },
                headers={
                    "x-provider-api-key": "AQ.TestSecret123",
                    "x-optimizer-mode": "off",
                },
            )
    assert resp.status_code == 502
    assert resp.json()["error"]["message"] == AUTH_REJECTED_MSG
    assert "AQ." not in resp.text
    mock_call.assert_called_once()


def test_ui_key_detection_supports_aq_and_aiza_as_gemini() -> None:
    index_html = (UI_DIR / "index.html").read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "styles.css?v=wp33" in index_html
    assert "app.js?v=wp33" in index_html
    assert "AQ. / AIza" in index_html

    assert 'k.startsWith("AQ.") || k.startsWith("AIza")' in app_js
    assert "Gemini detected" in app_js
    assert "Groq detected" in app_js
    assert "Unknown format" in app_js
    assert "return detectKeyProvider(apiKey).model;" in app_js
    infer_block = app_js[app_js.index("function pgInferModel("):app_js.index("function pgLoadPreset(")]
    assert "openai/gpt-4o-mini" not in infer_block

    res = subprocess.run(["node", "--check", str(UI_DIR / "app.js")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
