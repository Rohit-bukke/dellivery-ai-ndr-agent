"""Repository for durable TMSAction records."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.enums import TMSActionState
from app.models.tms_action import TMSAction
from app.repositories.base import BaseRepository


class TMSActionRepository(BaseRepository):
    def get_by_id(self, action_id: uuid.UUID) -> TMSAction | None:
        return self.session.get(TMSAction, action_id)

    def get_by_idempotency_key(self, idempotency_key: str) -> TMSAction | None:
        stmt = select(TMSAction).where(TMSAction.idempotency_key == idempotency_key)
        return self.session.scalar(stmt)

    def list_for_shipment(self, shipment_id: uuid.UUID) -> list[TMSAction]:
        stmt = (
            select(TMSAction)
            .where(TMSAction.shipment_id == shipment_id)
            .order_by(TMSAction.created_at.desc())
        )
        return list(self.session.scalars(stmt).all())

    def list_by_state(self, state: TMSActionState, *, limit: int = 100) -> list[TMSAction]:
        stmt = (
            select(TMSAction)
            .where(TMSAction.state == state.value)
            .order_by(TMSAction.updated_at.asc())
            .limit(limit)
        )
        return list(self.session.scalars(stmt).all())

    def list_actions(
        self,
        *,
        state: str | None = None,
        action_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TMSAction]:
        stmt = select(TMSAction).order_by(TMSAction.created_at.desc()).offset(offset).limit(limit)
        if state is not None:
            stmt = stmt.where(TMSAction.state == state)
        if action_type is not None:
            stmt = stmt.where(TMSAction.action_type == action_type)
        return list(self.session.scalars(stmt).all())

    def has_active_or_confirmed_action(
        self,
        shipment_id: uuid.UUID,
        action_type: str,
    ) -> TMSAction | None:
        """Find any PENDING, UNKNOWN, or CONFIRMED action of the same type for a shipment."""
        stmt = (
            select(TMSAction)
            .where(
                TMSAction.shipment_id == shipment_id,
                TMSAction.action_type == action_type,
                TMSAction.state.in_(
                    [
                        TMSActionState.PENDING.value,
                        TMSActionState.UNKNOWN.value,
                        TMSActionState.CONFIRMED.value,
                    ]
                ),
            )
            .order_by(TMSAction.created_at.desc())
            .limit(1)
        )
        return self.session.scalar(stmt)

    def add(self, action: TMSAction) -> TMSAction:
        self.session.add(action)
        self.session.flush()
        return action
