"""NDREvent and sync API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class NDREventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    ndr_id: str
    shipment_id: uuid.UUID
    reason_code: str
    courier_remark: str
    attempt_no: int
    attempted_at: datetime
    ingestion_source: str
    processing_status: str
    raw_payload_redacted: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class NDRSyncRequest(BaseModel):
    start_page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=50)
    max_pages: int | None = Field(default=None, ge=1)


class NDRSyncResponse(BaseModel):
    pages_fetched: int
    events_seen: int
    events_created: int
    events_skipped_duplicate: int
    shipments_created: int
    shipments_updated: int
