"""Tests for SQLAlchemy model constraints, uniqueness, check constraints, and relationships."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    BrandConfiguration,
    Conversation,
    Message,
    NDREvent,
    Shipment,
    ShipmentTimelineEvent,
    TMSAction,
)
from app.models.enums import (
    ConversationChannel,
    MessageDirection,
    MessageSenderType,
    NDRReasonCode,
    TMSActionState,
    TMSActionType,
)


def _create_base_graph(session: Session):
    brand = BrandConfiguration(brand_name="TestBrand", slug="testbrand")
    session.add(brand)
    session.flush()

    shipment = Shipment(
        awb="AWB_MODEL_1",
        brand_id=brand.id,
        cod_amount=Decimal("499.00"),
        customer_name="Test Recipient",
        customer_phone="9000000099",
        customer_phone_hash="a" * 64,
        address_line1="99, Example Test Avenue",
        address_city="Bengaluru",
        address_pincode="560001",
    )
    session.add(shipment)
    session.flush()

    ndr = NDREvent(
        ndr_id="NDR_MODEL_1",
        shipment_id=shipment.id,
        reason_code=NDRReasonCode.CUSTOMER_NOT_REACHABLE.value,
        courier_remark="No answer",
        attempt_no=1,
        attempted_at=datetime.now(UTC),
    )
    session.add(ndr)
    session.flush()
    return brand, shipment, ndr


def test_unique_idempotency_key_and_durable_states(db_session: Session) -> None:
    _brand, shipment, ndr = _create_base_graph(db_session)

    action1 = TMSAction(
        shipment_id=shipment.id,
        ndr_event_id=ndr.id,
        action_type=TMSActionType.REATTEMPT.value,
        state=TMSActionState.PENDING.value,
        idempotency_key="idem_unique_1",
        payload_hash="h" * 64,
    )
    db_session.add(action1)
    db_session.commit()

    # Verify all four durable states are accepted by CHECK constraint.
    for st in (
        TMSActionState.CONFIRMED,
        TMSActionState.UNKNOWN,
        TMSActionState.FAILED,
        TMSActionState.PENDING,
    ):
        action1.state = st.value
        db_session.commit()

    # Duplicate idempotency key must raise IntegrityError.
    dup = TMSAction(
        shipment_id=shipment.id,
        ndr_event_id=ndr.id,
        action_type=TMSActionType.REATTEMPT.value,
        state=TMSActionState.PENDING.value,
        idempotency_key="idem_unique_1",
        payload_hash="h" * 64,
    )
    db_session.add(dup)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_invalid_tms_action_state_rejected(db_session: Session) -> None:
    _brand, shipment, ndr = _create_base_graph(db_session)
    bad = TMSAction(
        shipment_id=shipment.id,
        ndr_event_id=ndr.id,
        action_type=TMSActionType.REATTEMPT.value,
        state="BOGUS_STATE",
        idempotency_key="idem_bad_state",
        payload_hash="p" * 64,
    )
    db_session.add(bad)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_brand_constraints_and_unique_conversation_channel(db_session: Session) -> None:
    _brand, shipment, ndr = _create_base_graph(db_session)

    conv1 = Conversation(
        shipment_id=shipment.id,
        ndr_event_id=ndr.id,
        channel=ConversationChannel.WHATSAPP.value,
    )
    db_session.add(conv1)
    db_session.commit()

    conv_dup = Conversation(
        shipment_id=shipment.id,
        ndr_event_id=ndr.id,
        channel=ConversationChannel.WHATSAPP.value,
    )
    db_session.add(conv_dup)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    bad_brand = BrandConfiguration(
        brand_name="InvalidBrand",
        slug="invalidbrand",
        max_reattempt_days=10,  # exceeds check <= 3
    )
    db_session.add(bad_brand)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_shipment_negative_cod_and_cascade_relationships(db_session: Session) -> None:
    brand, shipment, ndr = _create_base_graph(db_session)

    msg_conv = Conversation(shipment_id=shipment.id, ndr_event_id=ndr.id)
    db_session.add(msg_conv)
    db_session.flush()
    db_session.add(
        Message(
            conversation_id=msg_conv.id,
            direction=MessageDirection.INBOUND.value,
            sender_type=MessageSenderType.CUSTOMER.value,
            content_redacted="Kal subah bhej dijiye",
        )
    )
    db_session.add(
        ShipmentTimelineEvent(
            shipment_id=shipment.id,
            ndr_event_id=ndr.id,
            event_type="TEST_EVENT",
            actor="SYSTEM",
            summary="Created",
        )
    )
    db_session.commit()

    # Negative COD rejected
    bad_ship = Shipment(
        awb="AWB_NEG_COD",
        brand_id=brand.id,
        cod_amount=Decimal("-10.00"),
        customer_name="X",
        customer_phone="9876543211",
        customer_phone_hash="b" * 64,
        address_line1="12 Road",
        address_city="Delhi",
        address_pincode="110001",
    )
    db_session.add(bad_ship)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    # Deleting shipment cascades to child NDR/conversation/messages/timeline.
    db_session.delete(shipment)
    db_session.commit()
    assert db_session.query(NDREvent).count() == 0
    assert db_session.query(Conversation).count() == 0
    assert db_session.query(Message).count() == 0
    assert db_session.query(ShipmentTimelineEvent).count() == 0
