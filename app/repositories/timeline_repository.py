"""Repository for append-only ShipmentTimelineEvent audit entries."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from app.models.enums import TimelineActor
from app.models.timeline_event import ShipmentTimelineEvent
from app.repositories.base import BaseRepository
from app.security.pii import default_pii_redactor


class TimelineRepository(BaseRepository):
    def record(
        self,
        *,
        shipment_id: uuid.UUID,
        event_type: str,
        summary: str,
        actor: TimelineActor = TimelineActor.SYSTEM,
        ndr_event_id: uuid.UUID | None = None,
        tms_action_id: uuid.UUID | None = None,
        details: dict[str, Any] | None = None,
    ) -> ShipmentTimelineEvent:
        """Append a PII-redacted timeline entry."""
        entry = ShipmentTimelineEvent(
            shipment_id=shipment_id,
            ndr_event_id=ndr_event_id,
            tms_action_id=tms_action_id,
            event_type=event_type,
            actor=actor.value,
            summary=default_pii_redactor.redact_text(summary),
            details_json=default_pii_redactor.redact_payload(details or {}),
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def list_for_shipment(self, shipment_id: uuid.UUID) -> list[ShipmentTimelineEvent]:
        stmt = (
            select(ShipmentTimelineEvent)
            .where(ShipmentTimelineEvent.shipment_id == shipment_id)
            .order_by(
                ShipmentTimelineEvent.occurred_at.asc(),
                ShipmentTimelineEvent.created_at.asc(),
            )
        )
        return list(self.session.scalars(stmt).all())
