"""Tests for PII redaction service and logging filter."""

from __future__ import annotations

import json
import logging

from app.core.logging import PIIRedactionFilter, RedactingJSONFormatter
from app.security.pii import (
    ADDRESS_PLACEHOLDER,
    NAME_PLACEHOLDER,
    PHONE_PLACEHOLDER,
    PIIRedactor,
)


def test_redacts_phones_names_and_addresses_in_text() -> None:
    redactor = PIIRedactor(known_names=["Ria Example"])
    raw = (
        "Customer Ria Example called from +91 98765-43210 and 9000000011. "
        "Deliver to Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038."
    )
    scrubbed = redactor.redact_text(raw)
    assert "Ria Example" not in scrubbed
    assert "98765" not in scrubbed
    assert "9000000011" not in scrubbed
    assert "Flat 302" not in scrubbed
    assert "SBI ATM" not in scrubbed
    assert NAME_PLACEHOLDER in scrubbed
    assert PHONE_PLACEHOLDER in scrubbed
    assert ADDRESS_PLACEHOLDER in scrubbed
    # 6-digit pincode is not misclassified as a phone number
    assert "560038" in scrubbed


def test_redacts_nested_payload_while_preserving_item_names() -> None:
    redactor = PIIRedactor()
    payload = {
        "ndr_id": "NDR_SYNTH_0001",
        "customer": {"name": "Neha Testcase", "phone": "9000000012", "preferred_language": None},
        "address": {"line1": "505, Demo Plaza", "city": "Delhi", "pincode": "110033"},
        "items": [{"sku": "SKU1376", "name": "Kurta", "qty": 1}],
        "note": "Neha Testcase asked to call 9000000012",
    }
    redacted = redactor.redact_payload(payload)
    assert redacted["customer"]["name"] == NAME_PLACEHOLDER
    assert redacted["customer"]["phone"] == PHONE_PLACEHOLDER
    assert redacted["address"]["line1"] == ADDRESS_PLACEHOLDER
    assert redacted["address"]["pincode"] == "110033"
    # Item product name must remain readable
    assert redacted["items"][0]["name"] == "Kurta"
    # Harvested customer name must also be scrubbed from sibling free text
    assert "Neha Testcase" not in redacted["note"]
    assert "9000000012" not in redacted["note"]


def test_logging_filter_and_json_formatter_scrub_pii() -> None:
    record = logging.LogRecord(
        name="test.logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed calling %s at Flat 12, Green Park",
        args=("9000000013",),
        exc_info=None,
    )
    record.customer_phone = "9000000013"
    record.line1 = "707, Sample Square"

    PIIRedactionFilter().filter(record)
    formatted = RedactingJSONFormatter().format(record)
    parsed = json.loads(formatted)

    assert "9000000013" not in formatted
    assert "Flat 12" not in formatted
    assert "707, Sample Square" not in formatted
    assert parsed["extra"]["customer_phone"] == PHONE_PLACEHOLDER
    assert parsed["extra"]["line1"] == ADDRESS_PLACEHOLDER
