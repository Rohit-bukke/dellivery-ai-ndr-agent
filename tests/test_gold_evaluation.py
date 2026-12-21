"""Regression test executing all 300 gold conversations through the engine + mock TMS write-back."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.eval.harness import run_gold_evaluation
from app.services.tms_action_service import TMSActionService

GOLD_PATH = Path("data/raw/dellivery_pack_v1/sample_conversations.jsonl")


@pytest.mark.skipif(not GOLD_PATH.exists(), reason="Raw dataset pack not present")
def test_300_gold_conversations_with_mock_tms_writeback() -> None:
    # Build lightweight in-process mock TMS stub conforming to TMSClient for fast deterministic eval.
    from app.integrations.tms.contracts import (
        ExternalActionResult,
        ExternalReconciliationResult,
        PincodeServiceabilityResult,
    )

    class FastEvalTMS:
        def __init__(self) -> None:
            self.actions: dict[str, ExternalActionResult] = {}

        def _record(self, ndr_id: str, action_type: str, idem: str) -> ExternalActionResult:
            if idem in self.actions:
                return self.actions[idem]
            res = ExternalActionResult(
                external_action_id=f"eval_{len(self.actions)+1}",
                ndr_id=ndr_id,
                action_type=action_type,
                idempotency_key=idem,
                status="CONFIRMED",
                http_status=200,
                attempts=1,
            )
            self.actions[idem] = res
            return res

        def check_pincode(self, pincode: str) -> PincodeServiceabilityResult:
            ok = len(pincode) == 6 and pincode.isdigit() and pincode[0] in "12345678"
            return PincodeServiceabilityResult(
                pincode=pincode,
                serviceable=ok,
                reason=None if ok else "UNSERVICEABLE_AREA",
            )

        def schedule_reattempt(self, *, ndr_id, delivery_date, slot, idempotency_key, notes=None):
            return self._record(ndr_id, "REATTEMPT", idempotency_key)

        def update_address(self, *, ndr_id, line1, landmark, pincode, idempotency_key, city=None):
            return self._record(ndr_id, "ADDRESS_UPDATE", idempotency_key)

        def send_prepaid_link(self, *, ndr_id, idempotency_key, send_sms=True):
            return self._record(ndr_id, "PREPAID_LINK", idempotency_key)

        def mark_rto(self, *, ndr_id, reason, idempotency_key):
            return self._record(ndr_id, "MARK_RTO", idempotency_key)

        def opt_out(self, *, ndr_id, idempotency_key, reason="CUSTOMER_REQUESTED_STOP"):
            return self._record(ndr_id, "OPT_OUT", idempotency_key)

        def lookup_action_by_idempotency_key(self, idempotency_key: str):
            found = self.actions.get(idempotency_key)
            if not found:
                return ExternalReconciliationResult(found=False)
            return ExternalReconciliationResult(
                found=True,
                external_action_id=found.external_action_id,
                status=found.status,
            )

    eval_tms = FastEvalTMS()
    report = run_gold_evaluation(
        GOLD_PATH,
        action_service_factory=lambda sess: TMSActionService(sess, eval_tms),  # type: ignore[arg-type]
    )

    assert report.total_conversations == 300
    assert report.opt_out_detected == 15
    assert report.must_reject_pincode_rejected == 11
    assert report.no_promise_compliant == 17
    assert report.no_reply_one_reminder_escalated == 21
    assert report.false_success_confirmations == 0
    assert report.outcome_accuracy >= 0.99
    assert report.verified_rescued_count == 183  # 97 reattempt + 55 address_update + 31 prepaid
