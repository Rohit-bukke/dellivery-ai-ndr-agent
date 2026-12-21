"""BrandConfiguration API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class BrandCreate(BaseModel):
    brand_name: str = Field(min_length=1, max_length=120)
    default_language: str = Field(default="en", max_length=16)
    allow_prepaid_switch: bool = True
    max_reattempt_days: int = Field(default=3, ge=1, le=3)
    no_sunday_delivery: bool = True
    allowed_slots: list[str] = Field(default_factory=lambda: ["morning", "afternoon", "evening"])
    max_reminders: int = Field(default=1, ge=0, le=3)
    tone: str = Field(default="polite", pattern="^(polite|friendly|concise|professional)$")
    allowed_actions: list[str] = Field(
        default_factory=lambda: ["REATTEMPT", "ADDRESS_UPDATE", "PREPAID_LINK", "MARK_RTO"]
    )
    allowed_languages: list[str] = Field(
        default_factory=lambda: ["en", "hi", "hinglish", "ta"]
    )
    cost_alert_threshold_inr: Decimal = Field(default=Decimal("10.00"), ge=0)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class BrandUpdate(BaseModel):
    is_active: bool | None = None
    default_language: str | None = Field(default=None, max_length=16)
    allow_prepaid_switch: bool | None = None
    max_reattempt_days: int | None = Field(default=None, ge=1, le=3)
    no_sunday_delivery: bool | None = None
    allowed_slots: list[str] | None = None
    max_reminders: int | None = Field(default=None, ge=0, le=3)
    tone: str | None = Field(default=None, pattern="^(polite|friendly|concise|professional)$")
    allowed_actions: list[str] | None = None
    allowed_languages: list[str] | None = None
    cost_alert_threshold_inr: Decimal | None = Field(default=None, ge=0)


class BrandRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    brand_name: str
    slug: str
    is_active: bool
    default_language: str
    allow_prepaid_switch: bool
    allow_discounts: bool
    allow_refund_promises: bool
    max_reattempt_days: int
    no_sunday_delivery: bool
    allowed_slots: list[str]
    max_reminders: int
    tone: str
    allowed_actions: list[str]
    allowed_languages: list[str]
    cost_alert_threshold_inr: Decimal
    metadata_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime
