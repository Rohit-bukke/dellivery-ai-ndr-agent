"""Environment-driven configuration for the local Mock TMS."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class MockTMSSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    mock_tms_api_key: str = "dev-mock-key"
    mock_tms_dataset_path: str = "data/raw/dellivery_pack_v1/ndr_events.jsonl"
    mock_tms_rate_limit_per_minute: int = Field(default=30, ge=1)
    mock_tms_enforce_rate_limit: bool = True
    mock_tms_error_500_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    mock_tms_drop_response_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    mock_tms_latency_ms: int = Field(default=0, ge=0)
    mock_tms_unserviceable_pincodes: str = "000000,999999,110099,400099"
    mock_tms_max_records: int = Field(default=2000, ge=1)

    def unserviceable_pincode_set(self) -> set[str]:
        return {
            code.strip()
            for code in self.mock_tms_unserviceable_pincodes.split(",")
            if code.strip()
        }
