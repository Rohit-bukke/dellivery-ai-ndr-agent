"""Shipment and timeline API schemas (PII-minimized)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class ShipmentRead(BaseModel):
    """Shipment representation excluding raw customer name, phone, and street address."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    awb: str
    brand_id: uuid.UUID
    payment_mode: str
    cod_amount: Decimal
    current_status: str
    attempt_count: int
    customer_phone_hash: str
    preferred_language: str | None
    opted_out: bool
    opted_out_at: datetime | None
    address_city: str
    address_pincode: str
    items_json: list[dict[str, Any]]
    latest_ndr_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ShipmentTimelineEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    shipment_id: uuid.UUID
    ndr_event_id: uuid.UUID | None
    tms_action_id: uuid.UUID | None
    event_type: str
    actor: str
    summary: str
    details_json: dict[str, Any]
    occurred_at: datetime
    created_at: datetime
