"""Bearer auth, BYOK key/tenant resolution, redaction, rate limiting, and daily spend cap."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from collections import defaultdict, deque
from typing import Literal, Mapping

from fastapi import Header, HTTPException, Request

from app.settings import Settings

ALLOWED_BYOK_MODEL_PREFIXES = ("gemini/", "groq/", "openai/", "anthropic/")
SENSITIVE_HEADERS = frozenset({"authorization", "x-api-key", "x-provider-api-key"})

_PREFIX_SECRET_RE = re.compile(
    r"(Bearer\s+|api[-_]?key\s*[:=]\s*|key\s+provided\s*:\s*)[^\s\"',;]+",
    re.I,
)
_RAW_SECRET_RE = re.compile(
    r"(AIza[0-9A-Za-z\-_.*]+|AQ\.[0-9A-Za-z\-_.*]+|sk-ant-[0-9A-Za-z\-_.*]+|sk-[0-9A-Za-z\-_.*]+|gsk_[0-9A-Za-z\-_.*]+)",
    re.I,
)
KNOWN_KEY_PREFIXES = ("AQ.", "AIza", "gsk_", "sk-ant-", "sk-")
UNKNOWN_KEY_FORMAT_MSG = (
    "Unrecognized key format — use a Gemini (AQ. / AIza...), "
    "Groq (gsk_...), or explicit provider/model setting."
)
AUTH_REJECTED_MSG = (
    "API key rejected by provider — verify your key and selected model."
)


def is_known_api_key_prefix(api_key: str) -> bool:
    """Return True when the API key starts with a recognized provider prefix."""
    cleaned = api_key.strip()
    return any(cleaned.startswith(p) for p in KNOWN_KEY_PREFIXES)


def redact_secrets(text: str) -> str:
    """Scrub API keys, Bearer tokens, and known provider key prefixes from text."""
    if not text:
        return text
    cleaned = _PREFIX_SECRET_RE.sub(r"\1[REDACTED]", str(text))
    return _RAW_SECRET_RE.sub("[REDACTED]", cleaned)


def friendly_upstream_error(exc: BaseException) -> str:
    """Return a safe, user-friendly message for upstream provider errors."""
    raw = f"{type(exc).__name__}: {exc}"
    lower = raw.lower()
    if any(
        tok in lower
        for tok in (
            "authenticationerror",
            "incorrect api key",
            "invalid api key",
            "invalid_api_key",
            "api_key_invalid",
            "unauthorized",
            "401",
        )
    ):
        return AUTH_REJECTED_MSG
    return redact_secrets(raw)[:200]


def redact_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Return a copy of headers with sensitive auth/key headers masked."""
    return {
        k: ("[REDACTED]" if k.lower() in SENSITIVE_HEADERS else v)
        for k, v in headers.items()
    }


def derive_tenant_id(api_key: str, salt: str | None = None) -> str:
    """Derive a non-reversible tenant_id from a caller API key using HMAC-SHA256."""
    effective_salt = salt if salt is not None else os.environ.get("SERVER_TENANT_SALT", "dev-salt")
    digest = hmac.new(
        effective_salt.encode("utf-8"),
        api_key.strip().encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"tnt_{digest[:24]}"


def validate_byok_model(model: str | None) -> str | None:
    if model is None:
        return None
    cleaned = model.strip()
    if not cleaned:
        return None
    if not cleaned.startswith(ALLOWED_BYOK_MODEL_PREFIXES):
        allowed = ", ".join(ALLOWED_BYOK_MODEL_PREFIXES)
        raise HTTPException(422, f"x-model must start with one of: {allowed}")
    return cleaned


def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


def resolve_byok_context(
    request: Request,
    *,
    route_kind: Literal["openai", "anthropic", "app"] = "app",
    require_key_if_strict: bool = True,
) -> tuple[str | None, str | None, str]:
    """Resolve (api_key, model_override, tenant_id) for the current request.

    Never mutates os.environ. When auth_mode=='byok' and allow_server_key is False,
    raises 401 with a JSON hint if no caller key is supplied on live LLM routes.
    """
    settings: Settings = request.app.state.settings
    provider_hdr = (request.headers.get("x-provider-api-key") or "").strip() or None
    x_api_key = (request.headers.get("x-api-key") or "").strip() or None
    bearer = _extract_bearer(request.headers.get("authorization"))
    server_token = (settings.api_bearer_token or "").strip()
    if bearer and server_token and server_token != "change-me" and bearer == server_token:
        bearer = None  # server bearer token, not a provider key

    api_key: str | None = None
    if route_kind == "openai":
        api_key = provider_hdr or bearer
    elif route_kind == "anthropic":
        api_key = provider_hdr or x_api_key
    else:
        api_key = provider_hdr

    model_override = validate_byok_model(request.headers.get("x-model"))

    if api_key:
        tenant_id = derive_tenant_id(api_key, settings.server_tenant_salt)
        return api_key, model_override, tenant_id

    if settings.auth_mode == "byok" and not settings.allow_server_key and require_key_if_strict:
        raise HTTPException(
            status_code=401,
            detail={
                "error": "missing_api_key",
                "hint": "BYOK mode requires a provider API key via x-provider-api-key "
                "(or Authorization: Bearer / x-api-key on /v1 proxy routes).",
            },
        )

    return None, model_override, "default"


def require_bearer(
    request: Request, authorization: str | None = Header(default=None)
) -> None:
    settings: Settings = request.app.state.settings
    if settings.auth_mode == "byok":
        if request.url.path in ("/v1/chat/completions", "/v1/messages"):
            return
        if (request.headers.get("x-provider-api-key") or "").strip():
            return
    token = settings.api_bearer_token
    if not token or token == "change-me":
        return  # local dev: auth disabled
    if authorization != f"Bearer {token}":
        raise HTTPException(401, "missing or invalid bearer token")


class SlidingWindowRateLimiter:
    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        window = self.hits[key]
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= self.per_minute:
            raise HTTPException(429, "rate limit exceeded, retry in a minute")
        window.append(now)


async def enforce_daily_spend(
    sessions_repo, cap_usd: float, tenant_id: str = "default"
) -> None:
    import inspect

    params = inspect.signature(sessions_repo.daily_spend).parameters
    if "tenant_id" in params:
        spent = await sessions_repo.daily_spend(tenant_id=tenant_id)
    else:
        spent = await sessions_repo.daily_spend()
    if spent >= cap_usd:
        raise HTTPException(
            402, f"daily spend cap reached (${spent:.2f} >= ${cap_usd:.2f}); new sessions rejected"
        )
