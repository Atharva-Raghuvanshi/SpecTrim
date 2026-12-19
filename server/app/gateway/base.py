"""Gateway contracts shared by all implementations (FR-23/25)."""
from __future__ import annotations

import inspect
from typing import Mapping, Protocol

from pydantic import BaseModel


class GatewayError(RuntimeError):
    """Permanent gateway failure (after retries/fallbacks are exhausted)."""


class GatewayRateLimited(GatewayError):
    """Rate limited (429) even after backoff retries."""


class Usage(BaseModel):
    """Provider-reported token usage. Never estimated here."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class CompletionResult(BaseModel):
    stage: str
    model: str
    text: str
    usage: Usage
    latency_ms: int
    cost_usd: float | None = None  # provider price-table estimate, None when unknown


class Gateway(Protocol):
    def complete(self, stage: str, messages: list[dict[str, str]]) -> CompletionResult: ...


def call_gateway(
    gateway: Gateway,
    stage: str,
    messages: list[dict[str, str]],
    *,
    api_key: str | None = None,
    model_override: str | None = None,
) -> CompletionResult:
    """Invoke gateway.complete, forwarding api_key/model_override when supported."""
    kwargs: dict[str, object] = {}
    if api_key is not None or model_override is not None:
        params: Mapping[str, inspect.Parameter] = {}
        try:
            params = inspect.signature(gateway.complete).parameters
        except (TypeError, ValueError):
            params = {}
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if api_key is not None and ("api_key" in params or has_var_kw):
            kwargs["api_key"] = api_key
        if model_override is not None and ("model_override" in params or has_var_kw):
            kwargs["model_override"] = model_override
    return gateway.complete(stage, messages, **kwargs)  # type: ignore[call-arg]


class ScopedGateway:
    """Per-request Gateway wrapper binding caller BYOK api_key/model without mutating env."""

    def __init__(
        self,
        inner: Gateway,
        *,
        api_key: str | None = None,
        model_override: str | None = None,
    ) -> None:
        self._inner = inner
        self._api_key = api_key
        self._model_override = model_override

    def complete(self, stage: str, messages: list[dict[str, str]]) -> CompletionResult:
        return call_gateway(
            self._inner,
            stage,
            messages,
            api_key=self._api_key,
            model_override=self._model_override,
        )
