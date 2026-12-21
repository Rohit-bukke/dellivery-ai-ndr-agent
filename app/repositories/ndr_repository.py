"""Repository for NDREvent records."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.ndr_event import NDREvent
from app.repositories.base import BaseRepository


class NDREventRepository(BaseRepository):
    def get_by_id(self, event_id: uuid.UUID) -> NDREvent | None:
        return self.session.get(NDREvent, event_id)

    def get_by_ndr_id(self, ndr_id: str) -> NDREvent | None:
        stmt = select(NDREvent).where(NDREvent.ndr_id == ndr_id)
        return self.session.scalar(stmt)

    def list_events(
        self,
        *,
        reason_code: str | None = None,
        processing_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NDREvent]:
        stmt = select(NDREvent).order_by(NDREvent.attempted_at.desc()).offset(offset).limit(limit)
        if reason_code is not None:
            stmt = stmt.where(NDREvent.reason_code == reason_code)
        if processing_status is not None:
            stmt = stmt.where(NDREvent.processing_status == processing_status)
        return list(self.session.scalars(stmt).all())

    def add(self, event: NDREvent) -> NDREvent:
        self.session.add(event)
        self.session.flush()
        return event
