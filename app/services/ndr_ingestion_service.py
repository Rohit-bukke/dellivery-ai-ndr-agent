"""Service for paginated NDR event ingestion from any TMSClient."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from app.integrations.tms.contracts import ExternalNDREvent, TMSClient
from app.models.enums import (
    IngestionSource,
    NDRProcessingStatus,
    ShipmentStatus,
    TimelineActor,
)
from app.models.ndr_event import NDREvent
from app.models.shipment import Shipment
from app.repositories.brand_repository import BrandRepository
from app.repositories.ndr_repository import NDREventRepository
from app.repositories.shipment_repository import ShipmentRepository
from app.repositories.timeline_repository import TimelineRepository
from app.security.hashing import hash_pii_identifier
from app.security.pii import default_pii_redactor

logger = logging.getLogger(__name__)


def _parse_iso_timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass
class NDRSyncSummary:
    pages_fetched: int
    events_seen: int
    events_created: int
    events_skipped_duplicate: int
    shipments_created: int
    shipments_updated: int


class NDRIngestionService:
    """Polls TMS NDR pages and idempotently persists Shipment + NDREvent records."""

    def __init__(self, session: Session, tms_client: TMSClient) -> None:
        self.session = session
        self.tms_client = tms_client
        self.brands = BrandRepository(session)
        self.shipments = ShipmentRepository(session)
        self.ndr_events = NDREventRepository(session)
        self.timeline = TimelineRepository(session)

    def sync_all_pages(
        self,
        *,
        start_page: int = 1,
        page_size: int = 50,
        max_pages: int | None = None,
    ) -> NDRSyncSummary:
        """Iterate paginated NDR feed until has_more is False or max_pages reached."""
        summary = NDRSyncSummary(
            pages_fetched=0,
            events_seen=0,
            events_created=0,
            events_skipped_duplicate=0,
            shipments_created=0,
            shipments_updated=0,
        )
        page = start_page
        clamped_size = max(1, min(page_size, 50))

        while True:
            result = self.tms_client.fetch_ndr_page(page=page, page_size=clamped_size)
            summary.pages_fetched += 1
            for item in result.items:
                summary.events_seen += 1
                created_event, ship_created, ship_updated = self.ingest_event(
                    item,
                    source=IngestionSource.POLL,
                )
                if created_event:
                    summary.events_created += 1
                else:
                    summary.events_skipped_duplicate += 1
                if ship_created:
                    summary.shipments_created += 1
                elif ship_updated:
                    summary.shipments_updated += 1

            self.session.commit()
            logger.info(
                "Ingested NDR page",
                extra={
                    "page": page,
                    "page_items": len(result.items),
                    "total": result.total,
                    "has_more": result.has_more,
                },
            )
            if not result.has_more or not result.items:
                break
            if max_pages is not None and summary.pages_fetched >= max_pages:
                break
            page += 1

        return summary

    def ingest_event(
        self,
        item: ExternalNDREvent,
        *,
        source: IngestionSource = IngestionSource.POLL,
    ) -> tuple[bool, bool, bool]:
        """Persist one ExternalNDREvent idempotently.

        Returns (event_created, shipment_created, shipment_updated).
        """
        existing_event = self.ndr_events.get_by_ndr_id(item.ndr_id)
        if existing_event is not None:
            return False, False, False

        attempted_at = _parse_iso_timestamp(item.attempted_at)
        brand = self.brands.get_or_create_default(item.brand)

        shipment = self.shipments.get_by_awb(item.awb)
        shipment_created = False
        shipment_updated = False
        if shipment is None:
            shipment = Shipment(
                awb=item.awb,
                brand_id=brand.id,
                payment_mode=item.payment_mode,
                cod_amount=Decimal(str(item.cod_amount)),
                current_status=ShipmentStatus.NDR_OPEN.value,
                attempt_count=item.attempt_no,
                customer_name=item.customer_name,
                customer_phone=item.customer_phone,
                customer_phone_hash=hash_pii_identifier(item.customer_phone),
                preferred_language=item.preferred_language,
                address_line1=item.address_line1,
                address_city=item.address_city,
                address_pincode=item.address_pincode,
                items_json=item.items,
                latest_ndr_at=attempted_at,
            )
            self.shipments.add(shipment)
            shipment_created = True
        else:
            if item.attempt_no > shipment.attempt_count:
                shipment.attempt_count = item.attempt_no
            if shipment.latest_ndr_at is None or attempted_at > shipment.latest_ndr_at:
                shipment.latest_ndr_at = attempted_at
            if shipment.preferred_language is None and item.preferred_language:
                shipment.preferred_language = item.preferred_language
            shipment_updated = True

        redacted_payload = default_pii_redactor.redact_payload(
            item.raw or {"ndr_id": item.ndr_id, "awb": item.awb, "reason_code": item.reason_code},
            known_names=(item.customer_name,),
        )
        ndr_event = NDREvent(
            ndr_id=item.ndr_id,
            shipment_id=shipment.id,
            reason_code=item.reason_code,
            courier_remark=item.courier_remark,
            attempt_no=item.attempt_no,
            attempted_at=attempted_at,
            ingestion_source=source.value,
            processing_status=NDRProcessingStatus.NEW.value,
            raw_payload_redacted=redacted_payload,
        )
        self.ndr_events.add(ndr_event)
        self.timeline.record(
            shipment_id=shipment.id,
            ndr_event_id=ndr_event.id,
            event_type="NDR_EVENT_INGESTED",
            actor=TimelineActor.TMS,
            summary=f"Ingested NDR {item.ndr_id} ({item.reason_code}, attempt {item.attempt_no}).",
            details={
                "ndr_id": item.ndr_id,
                "reason_code": item.reason_code,
                "attempt_no": item.attempt_no,
                "source": source.value,
            },
        )
        return True, shipment_created, shipment_updated
