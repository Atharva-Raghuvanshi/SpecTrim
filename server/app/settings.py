"""Env-driven settings (requirements.md §4)."""
from __future__ import annotations

import os
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql://app:app@postgres:5432/qo"
    api_bearer_token: str = "change-me"
    groq_api_key: str = ""
    gemini_api_key: str = ""
    models_config: str = "config/models.yaml"
    active_config: str = "single_model"
    spend_cap_usd_per_day: float = 10.0
    max_cost_usd_per_session: float = 0.50
    max_questions_per_round: int = 3
    lease_seconds: int = 60
    lease_renew_seconds: int = 20
    rate_limit_per_min: int = 30
    log_level: str = "INFO"
    grafana_url: str = ""

    # WP26: BYOK + tenant isolation + serverless + transport security
    auth_mode: Literal["single", "byok"] = "single"
    allow_server_key: bool = True
    server_tenant_salt: str = "dev-salt"
    serverless_pipeline: bool = False
    run_migrations_on_startup: bool = True
    allowed_hosts: str = ""
    allowed_origins: str = ""

    def is_serverless_pipeline(self) -> bool:
        return bool(self.serverless_pipeline or os.environ.get("VERCEL", "") == "1")


def get_settings() -> Settings:
    return Settings()
