"""Tests for 50/page NDR feed pagination and idempotent re-sync."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent, Shipment
from app.services.ndr_ingestion_service import NDRIngestionService


def test_sync_all_pages_fifty_per_page_and_dedup(
    db_session: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    expected_total = len(mock_tms_app.state.store.events)
    expected_pages = (expected_total + 49) // 50

    service = NDRIngestionService(db_session, tms_client)
    first_run = service.sync_all_pages(page_size=50)

    assert first_run.pages_fetched == expected_pages
    assert first_run.events_seen == expected_total
    assert first_run.events_created == expected_total
    assert first_run.events_skipped_duplicate == 0
    assert db_session.query(NDREvent).count() == expected_total
    assert db_session.query(Shipment).count() == expected_total

    # Second sync must skip all duplicates cleanly.
    second_run = service.sync_all_pages(page_size=50)
    assert second_run.events_created == 0
    assert second_run.events_skipped_duplicate == expected_total
    assert db_session.query(NDREvent).count() == expected_total


def test_page_size_capped_at_fifty(tms_client: MockTMSClient) -> None:
    page = tms_client.fetch_ndr_page(page=1, page_size=200)
    assert len(page.items) <= 50
    assert page.page_size == 50
