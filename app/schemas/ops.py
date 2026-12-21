"""Schemas for ops queue, dashboard metrics, takeover, and shipment detail views."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.conversation import ConversationRead, MessageRead
from app.schemas.ndr import NDREventRead
from app.schemas.shipment import ShipmentRead, ShipmentTimelineEventRead
from app.schemas.tms_action import TMSActionRead


class OperatorActionRequest(BaseModel):
    operator: str | None = Field(default=None, max_length=120)


class HumanReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    operator: str | None = Field(default=None, max_length=120)


class ProcessMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ConversationTurnResponse(BaseModel):
    conversation_id: uuid.UUID
    agent_state: str
    decision: str
    intent: str | None = None
    language: str
    outbound_messages: list[str]
    tms_action_id: uuid.UUID | None = None
    tms_action_state: str | None = None
    action_confirmed: bool = False
    cost_inr: Decimal = Decimal("0.0000")
    token_count: int = 0
    policy_violations_blocked: list[str] = Field(default_factory=list)
    llm_called: bool = False


class MetricsOverviewResponse(BaseModel):
    total_ndr_shipments: int
    contacted_shipments: int
    engaged_customers: int
    resolved_shipments: int
    verified_rescued_shipments: int
    rescue_rate_percent: float
    rescue_rate_denominator: str
    avg_time_to_resolution_seconds: float | None
    pending_cases: int
    escalated_cases: int
    opted_out_cases: int
    human_takeover_cases: int
    total_ai_cost_inr: Decimal
    cost_per_verified_rescue_inr: Decimal | None
    ai_provider_mode: str
    tms_mode: str
    cost_note: str


class QueueItemResponse(BaseModel):
    shipment_id: uuid.UUID
    awb: str
    brand_name: str
    current_status: str
    cod_amount: Decimal
    attempt_count: int
    opted_out: bool
    address_city: str
    address_pincode: str
    ndr_id: str | None = None
    reason_code: str | None = None
    attempted_at: datetime | None = None
    language: str | None = None
    conversation_id: uuid.UUID | None = None
    conversation_status: str | None = None
    agent_state: str | None = None
    taken_over_by: str | None = None
    latest_action_type: str | None = None
    latest_action_state: str | None = None
    escalation_reason: str | None = None


class QueueListResponse(BaseModel):
    items: list[QueueItemResponse]
    total: int
    limit: int
    offset: int


class ShipmentDetailResponse(BaseModel):
    shipment: ShipmentRead
    brand_name: str
    pii_revealed: bool = False
    customer_pii: dict[str, Any] | None = None
    ndr_events: list[NDREventRead]
    conversation: ConversationRead | None = None
    messages: list[MessageRead]
    tms_actions: list[TMSActionRead]
    timeline: list[ShipmentTimelineEventRead]
