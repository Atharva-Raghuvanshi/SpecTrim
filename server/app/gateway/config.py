"""models.yaml loader (FR-24): stage -> model, temperature, max_tokens, fallbacks."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

DEFAULT_PATH = "config/models.yaml"


class ConfigError(RuntimeError):
    pass


def is_gemini_3(model: str) -> bool:
    """True for Gemini 3.x model IDs (sampling params like temperature omitted)."""
    m = model.strip().lower()
    return m.startswith("gemini/gemini-3") or m.startswith("gemini-3")


class StageModelCfg(BaseModel):
    model: str
    temperature: float | None = None
    max_tokens: int = 4096
    fallback_model: str | None = None
    reasoning_effort: str | None = None

    @model_validator(mode="after")
    def _validate_gemini_params(self) -> StageModelCfg:
        if self.reasoning_effort == "minimal" and "gemini-3.8-flash" in self.model.lower():
            raise ValueError("reasoning_effort='minimal' is not supported on gemini-3.8-flash")
        if self.temperature is None and not is_gemini_3(self.model):
            self.temperature = 0.2
        return self


class GatewayConfig(BaseModel):
    default: StageModelCfg
    stages: dict[str, StageModelCfg] = Field(default_factory=dict)

    def for_stage(self, stage: str) -> StageModelCfg:
        return self.stages.get(stage) or self.default


def _read_models_yaml(
    path: str | Path | None = None, active: str | None = None
) -> tuple[str, dict]:
    p = Path(path or os.environ.get("MODELS_CONFIG", DEFAULT_PATH))
    if not p.is_file():
        raise ConfigError(f"models config not found: {p}")
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    configs = data.get("configs") or {}
    name = active or os.environ.get("ACTIVE_CONFIG") or data.get("active")
    if not name or name not in configs:
        raise ConfigError(f"active config {name!r} not in {sorted(configs)}")
    return str(name), configs[name]


def resolve_config_name(path: str | Path | None = None, active: str | None = None) -> str:
    """Return the selected profile name (arg > ACTIVE_CONFIG env > yaml `active`)."""
    name, _ = _read_models_yaml(path, active)
    return name


def load_models_config(
    path: str | Path | None = None, active: str | None = None
) -> GatewayConfig:
    name, raw = _read_models_yaml(path, active)
    try:
        return GatewayConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid config {name!r}: {exc}") from exc
