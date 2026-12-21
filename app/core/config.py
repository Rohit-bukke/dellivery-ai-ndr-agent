"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings sourced from environment variables or a local .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "dellivery-ai-ndr-agent"
    app_env: str = "development"
    app_debug: bool = False
    log_level: str = "INFO"
    timezone: str = "Asia/Kolkata"

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/dellivery_ndr"
    db_echo: bool = False
    db_pool_pre_ping: bool = True

    # TMS Integration (mock by default; real sandbox contract is unverified)
    tms_mode: str = "mock"
    tms_base_url: str = "http://localhost:8001"
    tms_api_key: str = ""
    tms_timeout_seconds: float = Field(default=5.0, gt=0)
    tms_rate_limit_per_minute: int = Field(default=25, ge=1, le=30)
    tms_max_retries: int = Field(default=3, ge=0, le=10)
    tms_retry_base_delay_seconds: float = Field(default=0.5, ge=0.0)
    tms_retry_max_delay_seconds: float = Field(default=8.0, ge=0.0)
    tms_page_size: int = Field(default=50, ge=1, le=50)

    # Scheduling business rules (from client brief)
    reattempt_max_days_ahead: int = Field(default=3, ge=1, le=7)
    reattempt_exclude_sundays: bool = True


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
