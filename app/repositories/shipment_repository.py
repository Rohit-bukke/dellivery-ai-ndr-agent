"""Repository for Shipment records."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.models.shipment import Shipment
from app.repositories.base import BaseRepository


class ShipmentRepository(BaseRepository):
    def get_by_id(self, shipment_id: uuid.UUID) -> Shipment | None:
        return self.session.get(Shipment, shipment_id)

    def get_by_awb(self, awb: str) -> Shipment | None:
        stmt = select(Shipment).where(Shipment.awb == awb)
        return self.session.scalar(stmt)

    def list_shipments(
        self,
        *,
        status: str | None = None,
        opted_out: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Shipment]:
        stmt = select(Shipment).order_by(Shipment.updated_at.desc()).offset(offset).limit(limit)
        if status is not None:
            stmt = stmt.where(Shipment.current_status == status)
        if opted_out is not None:
            stmt = stmt.where(Shipment.opted_out.is_(opted_out))
        return list(self.session.scalars(stmt).all())

    def add(self, shipment: Shipment) -> Shipment:
        self.session.add(shipment)
        self.session.flush()
        return shipment
