"""Conversation and Message persistence API schemas (foundation only)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import ConversationChannel, MessageDirection, MessageSenderType


class ConversationCreate(BaseModel):
    ndr_id: str = Field(min_length=1, max_length=64)
    channel: ConversationChannel = ConversationChannel.WHATSAPP


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    shipment_id: uuid.UUID
    ndr_event_id: uuid.UUID
    channel: str
    status: str
    agent_state: str
    pending_action_type: str | None = None
    validation_errors_json: list[str] = Field(default_factory=list)
    last_intent: str | None = None
    last_decision: str | None = None
    escalation_reason: str | None = None
    ai_provider: str | None = None
    detected_language: str | None
    reminder_count: int
    taken_over_by: str | None
    taken_over_at: datetime | None
    total_cost_inr: Decimal
    resolved_outcome: str | None
    first_contacted_at: datetime | None = None
    last_customer_message_at: datetime | None
    resolved_at: datetime | None = None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class MessageCreate(BaseModel):
    direction: MessageDirection
    sender_type: MessageSenderType
    content: str = Field(min_length=1, max_length=4000)
    detected_language: str | None = Field(default=None, max_length=16)
    external_message_id: str | None = Field(default=None, max_length=120)


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    conversation_id: uuid.UUID
    direction: str
    sender_type: str
    content_redacted: str
    detected_language: str | None
    external_message_id: str | None
    token_count: int
    cost_inr: Decimal
    metadata_json: dict[str, Any]
    sent_at: datetime
    created_at: datetime
