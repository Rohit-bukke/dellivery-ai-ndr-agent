"""Tests for pincode validation (including truncated 5-digit cases) prior to address update."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import PincodeValidationError
from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent, Shipment, TMSAction
from app.models.enums import ShipmentStatus, TMSActionState
from app.services.tms_action_service import TMSActionService


@pytest.mark.parametrize("bad_pincode", ["40002", "11001", "41102", "64101", "80001", "22601"])
def test_truncated_five_digit_pincodes_from_dataset_are_rejected(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
    bad_pincode: str,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    service = TMSActionService(seeded_db, tms_client)

    with pytest.raises(PincodeValidationError):
        service.update_address(
            ndr_id=ndr.ndr_id,
            line1="Flat 302, Shanti Apartments",
            landmark="SBI ATM",
            pincode=bad_pincode,
        )
    assert seeded_db.query(TMSAction).count() == 0
    assert mock_tms_app.state.store.mutation_write_count == 0


def test_unserviceable_pincode_rejected_by_tms_before_write(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    service = TMSActionService(seeded_db, tms_client)

    with pytest.raises(PincodeValidationError) as exc_info:
        service.update_address(
            ndr_id=ndr.ndr_id,
            line1="15, Lake View",
            landmark="Metro Station",
            pincode="999999",
        )
    assert exc_info.value.details["reason"] == "UNSERVICEABLE_AREA"
    assert mock_tms_app.state.store.mutation_write_count == 0


def test_valid_serviceable_pincode_updates_address(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    service = TMSActionService(seeded_db, tms_client)

    action = service.update_address(
        ndr_id=ndr.ndr_id,
        line1="Flat 302, Shanti Apartments, Sector 21",
        landmark="SBI ATM",
        pincode="560038",
    )
    assert action.state == TMSActionState.CONFIRMED.value
    assert mock_tms_app.state.store.mutation_write_count == 1
    shipment = seeded_db.get(Shipment, ndr.shipment_id)
    assert shipment is not None
    assert shipment.current_status == ShipmentStatus.ADDRESS_UPDATED.value
    assert shipment.address_pincode == "560038"
