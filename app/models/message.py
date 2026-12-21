"""Message model storing redacted conversation turns and token/cost telemetry."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType, utc_now

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class Message(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Single message inside an NDR conversation (content stored PII-redacted)."""

    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(
            "direction IN ('INBOUND', 'OUTBOUND', 'SYSTEM')",
            name="ck_message_direction",
        ),
        CheckConstraint(
            "sender_type IN ('CUSTOMER', 'AI_AGENT', 'HUMAN_AGENT', 'SYSTEM')",
            name="ck_message_sender_type",
        ),
        CheckConstraint("token_count >= 0", name="ck_message_token_count_nonneg"),
        CheckConstraint("cost_inr >= 0", name="ck_message_cost_nonneg"),
        Index("ix_messages_conversation_sent_at", "conversation_id", "sent_at"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    sender_type: Mapped[str] = mapped_column(String(24), nullable=False)
    content_redacted: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    external_message_id: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
        unique=True,
    )
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_inr: Mapped[Decimal] = mapped_column(
        Numeric(10, 4),
        nullable=False,
        default=Decimal("0.0000"),
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")
