"""NDREvent model capturing each non-delivery report event synced from the TMS."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import JSONType, TimestampMixin, UUIDPrimaryKeyMixin, UUIDType
from app.models.enums import IngestionSource, NDRProcessingStatus

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.shipment import Shipment
    from app.models.timeline_event import ShipmentTimelineEvent
    from app.models.tms_action import TMSAction


class NDREvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Unique NDR event keyed by external ndr_id."""

    __tablename__ = "ndr_events"
    __table_args__ = (
        CheckConstraint("attempt_no >= 1", name="ck_ndr_attempt_no_pos"),
        CheckConstraint(
            "reason_code IN ('CUSTOMER_NOT_REACHABLE', 'ADDRESS_ISSUE', "
            "'FUTURE_DELIVERY_REQUESTED', 'CUSTOMER_REFUSED', 'COD_NOT_READY')",
            name="ck_ndr_reason_code",
        ),
        CheckConstraint(
            "processing_status IN ('NEW', 'IN_PROGRESS', 'RESOLVED', 'ESCALATED', 'OPTED_OUT')",
            name="ck_ndr_processing_status",
        ),
        CheckConstraint(
            "ingestion_source IN ('POLL', 'WEBHOOK', 'MANUAL')",
            name="ck_ndr_ingestion_source",
        ),
        Index("ix_ndr_events_status_attempted_at", "processing_status", "attempted_at"),
        Index("ix_ndr_events_shipment_attempt", "shipment_id", "attempt_no"),
    )

    ndr_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    shipment_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType,
        ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    courier_remark: Mapped[str] = mapped_column(Text, nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )
    ingestion_source: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=IngestionSource.POLL.value,
    )
    processing_status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=NDRProcessingStatus.NEW.value,
        index=True,
    )
    # PII-redacted copy of the incoming event payload for auditing/debugging.
    raw_payload_redacted: Mapped[dict[str, Any]] = mapped_column(
        JSONType,
        nullable=False,
        default=dict,
    )

    shipment: Mapped[Shipment] = relationship(back_populates="ndr_events")
    conversations: Mapped[list[Conversation]] = relationship(back_populates="ndr_event")
    tms_actions: Mapped[list[TMSAction]] = relationship(back_populates="ndr_event")
    timeline_events: Mapped[list[ShipmentTimelineEvent]] = relationship(back_populates="ndr_event")
