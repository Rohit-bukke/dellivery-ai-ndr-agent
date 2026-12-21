"""Conversation model for tracking customer outreach threads and human takeover."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin, UUIDType
from app.models.enums import ConversationChannel, ConversationStatus

if TYPE_CHECKING:
    from app.models.message import Message
    from app.models.ndr_event import NDREvent
    from app.models.shipment import Shipment
    from app.models.tms_action import TMSAction


class Conversation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Customer conversation scoped to an NDR event and communication channel."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("ndr_event_id", "channel", name="uq_conversations_ndr_channel"),
        CheckConstraint("reminder_count >= 0", name="ck_conversation_reminder_count_nonneg"),
        CheckConstraint("total_cost_inr >= 0", name="ck_conversation_cost_nonneg"),
        CheckConstraint(
            "channel IN ('WHATSAPP', 'SMS', 'WEB', 'VOICE')",
            name="ck_conversation_channel",
        ),
        CheckConstraint(
            "status IN ('OPEN', 'WAITING_CUSTOMER', 'REMINDER_SENT', "
            "'HUMAN_TAKEOVER', 'RESOLVED', 'OPTED_OUT', 'CLOSED')",
            name="ck_conversation_status",
        ),
        Index("ix_conversations_status_updated", "status", "updated_at"),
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
    channel: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ConversationChannel.WHATSAPP.value,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=ConversationStatus.OPEN.value,
        index=True,
    )
    detected_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    taken_over_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    taken_over_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_cost_inr: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        nullable=False,
        default=Decimal("0.0000"),
    )
    resolved_outcome: Mapped[str | None] = mapped_column(String(48), nullable=True)
    last_customer_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    shipment: Mapped[Shipment] = relationship(back_populates="conversations")
    ndr_event: Mapped[NDREvent] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="Message.sent_at.asc()",
    )
    tms_actions: Mapped[list[TMSAction]] = relationship(back_populates="conversation")
