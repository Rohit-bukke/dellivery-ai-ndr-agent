"""Smoke tests for FastAPI backend endpoints, PII minimization, and opt-out messaging guard."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_readiness(api_client: TestClient) -> None:
    assert api_client.get("/health").status_code == 200
    ready = api_client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["database"] == "ok"


def test_brand_crud_and_ndr_sync_and_opt_out_guard(api_client: TestClient) -> None:
    # Create brand config
    created_brand = api_client.post(
        "/api/v1/brands",
        json={"brand_name": "PilotBrand", "default_language": "hinglish"},
    )
    assert created_brand.status_code == 201
    brand_id = created_brand.json()["id"]
    assert api_client.get(f"/api/v1/brands/{brand_id}").status_code == 200

    # Sync one page (50 events) from mock TMS
    sync_resp = api_client.post("/api/v1/ndr-events/sync", json={"page_size": 50, "max_pages": 1})
    assert sync_resp.status_code == 200
    assert sync_resp.json()["events_created"] == 50

    # Shipment read endpoint must not expose raw customer phone or address_line1
    shipments = api_client.get("/api/v1/shipments?limit=1").json()
    assert len(shipments) == 1
    ship = shipments[0]
    assert "customer_phone" not in ship
    assert "address_line1" not in ship
    assert "customer_phone_hash" in ship

    # Conversation persistence foundation + STOP opt-out enforcement
    ndr_event = api_client.get("/api/v1/ndr-events?limit=1").json()[0]
    ndr_id = ndr_event["ndr_id"]
    target_ship = next(
        s for s in api_client.get("/api/v1/shipments?limit=50").json()
        if s["id"] == ndr_event["shipment_id"]
    )
    conv = api_client.post("/api/v1/conversations", json={"ndr_id": ndr_id})
    assert conv.status_code == 201
    conv_id = conv.json()["id"]

    # Confirm opt-out via TMS action
    opt_out_resp = api_client.post(
        "/api/v1/actions/opt-out",
        json={"ndr_id": ndr_id, "reason": "STOP"},
    )
    assert opt_out_resp.status_code == 200
    assert opt_out_resp.json()["state"] == "CONFIRMED"

    # Outbound agent message to opted-out customer must be rejected with 409
    blocked_msg = api_client.post(
        f"/api/v1/conversations/{conv_id}/messages",
        json={
            "direction": "OUTBOUND",
            "sender_type": "AI_AGENT",
            "content": "Would you like to reschedule?",
        },
    )
    assert blocked_msg.status_code == 409
    assert blocked_msg.json()["error"]["code"] == "CUSTOMER_OPTED_OUT"

    # Timeline recorded ingestion + conversation + pending + confirmed opt-out
    timeline = api_client.get(f"/api/v1/shipments/{target_ship['awb']}/timeline")
    assert timeline.status_code == 200
    event_types = {e["event_type"] for e in timeline.json()}
    assert {"NDR_EVENT_INGESTED", "CONVERSATION_CREATED", "TMS_ACTION_CONFIRMED"}.issubset(
        event_types
    )
