"""Application configuration loaded from environment variables."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings sourced from environment variables or local .env files."""

    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"),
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

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        """Ensure Neon/standard postgres:// or postgresql:// URLs use psycopg v3."""
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return "postgresql+psycopg://" + value[len("postgres://") :]
            if value.startswith("postgresql://"):
                return "postgresql+psycopg://" + value[len("postgresql://") :]
        return value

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

    # LLM / Conversation Engine
    llm_provider: str = "auto"  # "auto" (gemini if key present else mock), "gemini", "mock"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"
    gemini_timeout_seconds: float = Field(default=15.0, gt=0)
    # Configured INR per 1,000 tokens for Gemini cost tracking (estimates until billing reconciled)
    gemini_input_cost_inr_per_1k: float = Field(default=0.0085, ge=0.0)
    gemini_output_cost_inr_per_1k: float = Field(default=0.0340, ge=0.0)

    # Mandatory evaluation endpoints
    enable_eval_endpoints: bool = True

    # Security / Operations Console Auth (Phase 5 reads these too)
    app_secret_key: str = "CHANGE_ME_LOCAL_DEV_SECRET_MIN_32_CHARS"
    auth_token_ttl_minutes: int = Field(default=480, ge=5, le=10080)
    cors_allowed_origins: str = (
        "http://localhost:5173,http://localhost:3000,https://dellivery-ndr-frontend.vercel.app"
    )

    def cors_origins_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_allowed_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
