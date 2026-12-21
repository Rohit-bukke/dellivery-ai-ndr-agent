"""ShipmentTimelineEvent append-only audit log model."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, UUIDPrimaryKeyMixin, UUIDType, utc_now

if TYPE_CHECKING:
    from app.models.ndr_event import NDREvent
    from app.models.shipment import Shipment
    from app.models.tms_action import TMSAction


class ShipmentTimelineEvent(UUIDPrimaryKeyMixin, Base):
    """Append-only timeline entry capturing lifecycle and audit events (PII-redacted)."""

    __tablename__ = "shipment_timeline_events"
    __table_args__ = (
        CheckConstraint(
            "actor IN ('SYSTEM', 'TMS', 'CUSTOMER', 'HUMAN_AGENT', 'AI_AGENT')",
            name="ck_timeline_actor",
        ),
        Index("ix_timeline_shipment_occurred", "shipment_id", "occurred_at"),
    )

    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ndr_event_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType,
        ForeignKey("ndr_events.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tms_action_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType,
        ForeignKey("tms_actions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(24), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    shipment: Mapped[Shipment] = relationship(back_populates="timeline_events")
    ndr_event: Mapped[NDREvent | None] = relationship(back_populates="timeline_events")
    tms_action: Mapped[TMSAction | None] = relationship(back_populates="timeline_events")
