"""TMSAction model providing durable state tracking and pre-persisted idempotency keys."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType
from app.models.enums import TMSActionState

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.ndr_event import NDREvent
    from app.models.shipment import Shipment
    from app.models.timeline_event import ShipmentTimelineEvent


class TMSAction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Durable record of every outbound TMS mutation intent.

    State lifecycle:
      PENDING   -> persisted with idempotency_key BEFORE making any external write call.
      CONFIRMED -> external TMS explicitly confirmed execution (or reconciliation found it).
      FAILED    -> non-retryable rejection, exhausted explicit 5xx retries, or reconciled absent.
      UNKNOWN   -> ambiguous outcome (timeout / dropped response); MUST reconcile before retrying.
    """

    __tablename__ = "tms_actions"
    __table_args__ = (
        CheckConstraint(
            "action_type IN ('REATTEMPT', 'ADDRESS_UPDATE', 'PREPAID_LINK', "
            "'MARK_RTO', 'OPT_OUT')",
            name="ck_tms_action_type",
        ),
        CheckConstraint(
            "state IN ('PENDING', 'CONFIRMED', 'FAILED', 'UNKNOWN')",
            name="ck_tms_action_state",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_tms_action_attempt_count_nonneg"),
        Index("ix_tms_actions_state_next_retry", "state", "next_retry_at"),
        Index("ix_tms_actions_shipment_type_state", "shipment_id", "action_type", "state"),
    )

    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ndr_event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("ndr_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    state: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=TMSActionState.PENDING.value,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
        index=True,
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # PII-redacted snapshots suitable for ops inspection and logs.
    request_payload_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        nullable=False,
        default=dict,
    )
    response_payload_redacted: Mapped[dict[str, Any] | None] = mapped_column(
        JSONType,
        nullable=True,
    )
    external_action_id: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
        index=True,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    shipment: Mapped[Shipment] = relationship(back_populates="tms_actions")
    ndr_event: Mapped[NDREvent] = relationship(back_populates="tms_actions")
    conversation: Mapped[Conversation | None] = relationship(back_populates="tms_actions")
    timeline_events: Mapped[list[ShipmentTimelineEvent]] = relationship(
        back_populates="tms_action"
    )
