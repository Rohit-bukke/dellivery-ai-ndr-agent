"""TMSAction and pincode check API schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PincodeCheckResponse(BaseModel):
    pincode: str
    serviceable: bool
    city: str | None = None
    reason: str | None = None


class ReattemptActionRequest(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    delivery_date: date
    slot: Literal["morning", "afternoon", "evening"]
    notes: str | None = Field(default=None, max_length=300)
    conversation_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class AddressUpdateActionRequest(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    line1: str = Field(min_length=3, max_length=300)
    landmark: str = Field(min_length=2, max_length=200)
    pincode: str = Field(min_length=1, max_length=12)
    city: str | None = Field(default=None, max_length=100)
    conversation_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class PrepaidLinkActionRequest(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    send_sms: bool = True
    conversation_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class MarkRTOActionRequest(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(min_length=2, max_length=200)
    conversation_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class OptOutActionRequest(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="CUSTOMER_REQUESTED_STOP", max_length=200)
    conversation_id: uuid.UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class TMSActionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    shipment_id: uuid.UUID
    ndr_event_id: uuid.UUID
    conversation_id: uuid.UUID | None
    action_type: str
    state: str
    idempotency_key: str
    payload_hash: str
    request_payload_redacted: dict[str, Any]
    response_payload_redacted: dict[str, Any] | None
    external_action_id: str | None
    attempt_count: int
    last_http_status: int | None
    error_code: str | None
    error_message: str | None
    next_retry_at: datetime | None
    reconciled_at: datetime | None
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime
