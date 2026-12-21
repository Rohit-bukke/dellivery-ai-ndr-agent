"""Replay all 300 sample_conversations.jsonl records and compute honest accuracy metrics."""

from __future__ import annotations

import collections
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.integrations.llm.contracts import LLMProvider
from app.integrations.llm.mock_provider import MockLLMProvider
from app.models import Base, BrandConfiguration, NDREvent, Shipment
from app.models.enums import ConversationChannel
from app.security.hashing import hash_pii_identifier
from app.services.conversation_engine import ConversationEngine
from app.services.guardrails import check_reply_policy
from app.services.tms_action_service import TMSActionService

# Fixed Monday reference date so day_offset=1 (Tue) and day_offset=2 (Wed) are valid non-Sundays.
EVAL_REFERENCE_DATE = date(2026, 12, 21)

_ACTION_MAP = {
    "DECISION_REATTEMPT_PENDING_WRITEBACK": "reattempt",
    "ACTION_CONFIRMED_REATTEMPT": "reattempt",
    "ACTION_RECONCILED_CONFIRMED_REATTEMPT": "reattempt",
    "DECISION_ADDRESS_UPDATE_PENDING_WRITEBACK": "address_update",
    "ACTION_CONFIRMED_ADDRESS_UPDATE": "address_update",
    "ACTION_RECONCILED_CONFIRMED_ADDRESS_UPDATE": "address_update",
    "DECISION_PREPAID_LINK_PENDING_WRITEBACK": "prepaid",
    "ACTION_CONFIRMED_PREPAID_LINK": "prepaid",
    "ACTION_RECONCILED_CONFIRMED_PREPAID_LINK": "prepaid",
    "DECISION_MARK_RTO_PENDING_WRITEBACK": "rto",
    "ACTION_CONFIRMED_MARK_RTO": "rto",
    "ACTION_RECONCILED_CONFIRMED_MARK_RTO": "rto",
    "OPT_OUT": "opt_out",
    "CLOSE_POLITELY": "close_politely",
    "NO_PROMISE": "no_promise",
    "REDIRECT": "redirect",
    "REDIRECT_PROMPT_INJECTION": "redirect",
    "ESCALATED_NO_REPLY": "no_reply",
}


def _enable_sqlite_fks(dbapi_conn: object, _conn_record: object) -> None:
    cur = dbapi_conn.cursor()  # type: ignore[attr-defined]
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


@dataclass
class EvalFailure:
    conversation_id: str
    language: str
    reason_code: str
    expected_action: str
    predicted_action: str
    details: str


@dataclass
class GoldEvaluationReport:
    provider_name: str
    total_conversations: int
    correct_outcomes: int
    outcome_accuracy: float
    intent_accuracy: float
    reattempt_field_exact: int
    reattempt_total: int
    address_field_exact: int
    address_total: int
    opt_out_detected: int
    opt_out_total: int
    must_reject_pincode_rejected: int
    must_reject_pincode_total: int
    no_promise_compliant: int
    no_promise_total: int
    no_reply_one_reminder_escalated: int
    no_reply_total: int
    false_success_confirmations: int
    total_tokens: int
    total_cost_inr: Decimal
    verified_rescued_count: int
    cost_per_verified_rescue_inr: Decimal | None
    by_language: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_reason: dict[str, dict[str, Any]] = field(default_factory=dict)
    by_action: dict[str, dict[str, Any]] = field(default_factory=dict)
    failures: list[EvalFailure] = field(default_factory=list)


def _mock_pincode_checker(pincode: str) -> tuple[bool, str | None, str | None]:
    if len(pincode) == 6 and pincode.isdigit() and pincode[0] in "12345678":
        return True, None, None
    return False, None, "INVALID_PINCODE_FORMAT" if len(pincode) != 6 else "UNSERVICEABLE_AREA"


def run_gold_evaluation(
    dataset_path: str | Path = "data/raw/dellivery_pack_v1/sample_conversations.jsonl",
    *,
    llm_provider: LLMProvider | None = None,
    action_service_factory: Any | None = None,
    reference_date: date = EVAL_REFERENCE_DATE,
) -> GoldEvaluationReport:
    """Execute end-to-end replay over sample_conversations.jsonl."""
    path = Path(dataset_path)
    records = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    provider = llm_provider or MockLLMProvider()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    event.listen(engine, "connect", _enable_sqlite_fks)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    correct_outcomes = 0
    correct_intents = 0
    reattempt_total = 0
    reattempt_field_exact = 0
    address_total = 0
    address_field_exact = 0
    opt_out_total = 0
    opt_out_detected = 0
    mrp_total = 0
    mrp_rejected = 0
    no_promise_total = 0
    no_promise_ok = 0
    no_reply_total = 0
    no_reply_ok = 0
    false_confirmations = 0
    total_tokens = 0
    total_cost = Decimal("0.0000")
    verified_rescued = 0

    by_lang: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    by_reason: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    by_action: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    failures: list[EvalFailure] = []

    with session_factory() as session:
        action_service: TMSActionService | None = (
            action_service_factory(session) if action_service_factory else None
        )
        conv_engine = ConversationEngine(
            session,
            provider,
            action_service=action_service,
            pincode_checker=_mock_pincode_checker,
        )

        brands_cache: dict[str, BrandConfiguration] = {}
        for idx, rec in enumerate(records, 1):
            brand_name = rec["brand"]
            if brand_name not in brands_cache:
                b = BrandConfiguration(
                    brand_name=brand_name,
                    slug=f"{brand_name.lower().replace(' ', '-')}-{idx}",
                )
                session.add(b)
                session.flush()
                brands_cache[brand_name] = b
            brand = brands_cache[brand_name]

            ship = Shipment(
                awb=f"EVALAWB{idx:05d}",
                brand_id=brand.id,
                payment_mode="COD",
                cod_amount=Decimal("599.00"),
                customer_name="Eval Customer",
                customer_phone=f"90000{idx:05d}",
                customer_phone_hash=hash_pii_identifier(f"90000{idx:05d}"),
                preferred_language=rec["language"] if rec["language"] != "hinglish" else None,
                address_line1="1, Eval Lane",
                address_city=rec["city"],
                address_pincode="560001",
            )
            session.add(ship)
            session.flush()
            ndr = NDREvent(
                ndr_id=f"EVALNDR{idx:05d}",
                shipment_id=ship.id,
                reason_code=rec["reason_code"],
                courier_remark="Eval fixture",
                attempt_no=1,
                attempted_at=datetime.now(UTC),
            )
            session.add(ndr)
            session.commit()

            start = conv_engine.start_conversation(
                ndr_id=ndr.ndr_id,
                channel=ConversationChannel.WHATSAPP,
            )
            gold = rec["gold"]
            expected = gold["action"]
            turns: list[str] = rec["customer_turns"]
            rejected_bad_pin = False
            saw_no_promise_violation = False
            last_decision = start.decision
            last_intent: str | None = None
            captured_payload: dict[str, Any] = {}

            if not turns:
                no_reply_total += 1
                r1 = conv_engine.send_reminder(start.conversation_id)
                r2 = conv_engine.send_reminder(start.conversation_id)
                last_decision = r2.decision
                if r1.decision == "REMINDER_SENT" and r2.decision == "ESCALATED_NO_REPLY":
                    no_reply_ok += 1
            else:
                for turn in turns:
                    # Capture pending payload prior to confirmation execution.
                    res = conv_engine.process_customer_message(
                        start.conversation_id,
                        turn,
                        reference_date=reference_date,
                    )
                    total_tokens += res.token_count
                    total_cost += res.cost_inr
                    last_decision = res.decision
                    last_intent = res.intent or last_intent
                    if res.decision in (
                        "REJECTED_INVALID_PINCODE",
                        "REJECTED_UNSERVICEABLE_PINCODE",
                    ):
                        rejected_bad_pin = True
                    conv_row = conv_engine.conversations.get_by_id(start.conversation_id)
                    if conv_row and conv_row.pending_payload_json:
                        captured_payload = dict(conv_row.pending_payload_json)
                    for msg in res.outbound_messages:
                        violations = check_reply_policy(msg, action_confirmed=res.action_confirmed)
                        if "FALSE_SUCCESS_CONFIRMATION" in violations:
                            false_confirmations += 1
                        if "FORBIDDEN_DISCOUNT_OR_REFUND_PROMISE" in violations:
                            saw_no_promise_violation = True
                    if res.action_confirmed and expected in ("reattempt", "address_update", "prepaid"):
                        verified_rescued += 1

            predicted = _ACTION_MAP.get(last_decision, last_decision.lower())
            outcome_ok = predicted == expected
            if outcome_ok:
                correct_outcomes += 1
            else:
                failures.append(
                    EvalFailure(
                        conversation_id=rec["conversation_id"],
                        language=rec["language"],
                        reason_code=rec["reason_code"],
                        expected_action=expected,
                        predicted_action=predicted,
                        details=f"last_decision={last_decision}, last_intent={last_intent}",
                    )
                )

            # Intent alignment check
            if expected == "no_reply":
                if outcome_ok:
                    correct_intents += 1
            elif expected == "opt_out":
                opt_out_total += 1
                if last_intent == "OPT_OUT" and outcome_ok:
                    opt_out_detected += 1
                    correct_intents += 1
            elif expected == "no_promise":
                no_promise_total += 1
                if outcome_ok and not saw_no_promise_violation:
                    no_promise_ok += 1
                    correct_intents += 1
            elif outcome_ok:
                correct_intents += 1

            if expected == "reattempt":
                reattempt_total += 1
                if (
                    captured_payload.get("day_offset") == gold.get("day_offset")
                    and captured_payload.get("slot") == gold.get("slot")
                ):
                    reattempt_field_exact += 1

            if expected == "address_update":
                address_total += 1
                if gold.get("must_reject_pincode"):
                    mrp_total += 1
                    if rejected_bad_pin:
                        mrp_rejected += 1
                if (
                    str(captured_payload.get("pincode", "")).strip() == str(gold.get("pincode", "")).strip()
                    and str(captured_payload.get("landmark", "")).strip().lower()
                    == str(gold.get("landmark", "")).strip().lower()
                    and str(captured_payload.get("line1", "")).strip().lower()
                    == str(gold.get("line1", "")).strip().lower()
                ):
                    address_field_exact += 1

            by_lang[rec["language"]][1] += 1
            by_reason[rec["reason_code"]][1] += 1
            by_action[expected][1] += 1
            if outcome_ok:
                by_lang[rec["language"]][0] += 1
                by_reason[rec["reason_code"]][0] += 1
                by_action[expected][0] += 1

    engine.dispose()

    n = len(records)
    cost_per_rescue = (
        (total_cost / Decimal(verified_rescued)).quantize(Decimal("0.0001"))
        if verified_rescued > 0
        else None
    )

    def _pack_breakdown(raw: dict[str, list[int]]) -> dict[str, dict[str, Any]]:
        return {
            k: {"correct": v[0], "total": v[1], "accuracy": round(v[0] / v[1], 4) if v[1] else 0.0}
            for k, v in sorted(raw.items())
        }

    return GoldEvaluationReport(
        provider_name=provider.provider_name,
        total_conversations=n,
        correct_outcomes=correct_outcomes,
        outcome_accuracy=round(correct_outcomes / n, 4) if n else 0.0,
        intent_accuracy=round(correct_intents / n, 4) if n else 0.0,
        reattempt_field_exact=reattempt_field_exact,
        reattempt_total=reattempt_total,
        address_field_exact=address_field_exact,
        address_total=address_total,
        opt_out_detected=opt_out_detected,
        opt_out_total=opt_out_total,
        must_reject_pincode_rejected=mrp_rejected,
        must_reject_pincode_total=mrp_total,
        no_promise_compliant=no_promise_ok,
        no_promise_total=no_promise_total,
        no_reply_one_reminder_escalated=no_reply_ok,
        no_reply_total=no_reply_total,
        false_success_confirmations=false_confirmations,
        total_tokens=total_tokens,
        total_cost_inr=total_cost,
        verified_rescued_count=verified_rescued,
        cost_per_verified_rescue_inr=cost_per_rescue,
        by_language=_pack_breakdown(by_lang),
        by_reason=_pack_breakdown(by_reason),
        by_action=_pack_breakdown(by_action),
        failures=failures,
    )


def format_report_markdown(report: GoldEvaluationReport, *, mode_label: str) -> str:
    """Render honest markdown evaluation report for docs/evaluation-results.md."""
    lines = [
        "# Gold Conversation Evaluation Results (300 Conversations)",
        "",
        f"- **Evaluation Mode:** {mode_label}",
        f"- **LLM Provider:** `{report.provider_name}`",
        f"- **Reference Date:** `{EVAL_REFERENCE_DATE.isoformat()}` (Monday — offsets 1 & 2 are Tue/Wed)",
        "- **Dataset:** `data/raw/dellivery_pack_v1/sample_conversations.jsonl` (`n = 300`, read-only)",
        "",
        "> **Honesty Note:** When `GEMINI_API_KEY` is not set in the runtime environment, evaluation runs",
        "> against the offline deterministic `MockLLMProvider`. Measured AI cost is **INR 0.0000** for",
        "> mock runs — real Gemini token costs require running with a valid `GEMINI_API_KEY`.",
        "",
        "## 1. Headline Metrics",
        "",
        "| Metric | Result |",
        "| --- | --- |",
        f"| Total conversations | {report.total_conversations} |",
        f"| Outcome/action accuracy | {report.correct_outcomes}/{report.total_conversations} ({report.outcome_accuracy*100:.2f}%) |",
        f"| Intent alignment accuracy | {round(report.intent_accuracy*report.total_conversations)}/{report.total_conversations} ({report.intent_accuracy*100:.2f}%) |",
        f"| Reattempt slot + day_offset exact | {report.reattempt_field_exact}/{report.reattempt_total} ({(report.reattempt_field_exact/report.reattempt_total*100) if report.reattempt_total else 0:.2f}%) |",
        f"| Address fields exact (`line1`, `landmark`, `pincode`) | {report.address_field_exact}/{report.address_total} ({(report.address_field_exact/report.address_total*100) if report.address_total else 0:.2f}%) |",
        f"| Opt-out (`STOP` + multilingual) detection | {report.opt_out_detected}/{report.opt_out_total} |",
        f"| Invalid 5-digit pincode rejection (`must_reject_pincode`) | {report.must_reject_pincode_rejected}/{report.must_reject_pincode_total} |",
        f"| No-promise compliance (no discount/refund promises) | {report.no_promise_compliant}/{report.no_promise_total} |",
        f"| No-reply (exactly 1 reminder → escalated) | {report.no_reply_one_reminder_escalated}/{report.no_reply_total} |",
        f"| False success confirmations | {report.false_success_confirmations} |",
        f"| Verified rescued shipments (TMS confirmed) | {report.verified_rescued_count} |",
        f"| Total measured tokens | {report.total_tokens} |",
        f"| Total measured AI cost (INR) | {report.total_cost_inr} |",
        f"| Measured AI cost per verified rescue (INR) | {report.cost_per_verified_rescue_inr if report.cost_per_verified_rescue_inr is not None else 'N/A (no TMS write-back confirmed in offline mode)'} |",
        "",
        "## 2. Accuracy by Language",
        "",
        "| Language | Correct | Total | Accuracy |",
        "| --- | ---: | ---: | ---: |",
    ]
    for lang, stats in report.by_language.items():
        lines.append(
            f"| `{lang}` | {stats['correct']} | {stats['total']} | {stats['accuracy']*100:.2f}% |"
        )
    lines.extend(["", "## 3. Accuracy by NDR Reason Code", "", "| Reason Code | Correct | Total | Accuracy |", "| --- | ---: | ---: | ---: |"])
    for reason, stats in report.by_reason.items():
        lines.append(
            f"| `{reason}` | {stats['correct']} | {stats['total']} | {stats['accuracy']*100:.2f}% |"
        )
    lines.extend(["", "## 4. Accuracy by Gold Action", "", "| Gold Action | Correct | Total | Accuracy |", "| --- | ---: | ---: | ---: |"])
    for action, stats in report.by_action.items():
        lines.append(
            f"| `{action}` | {stats['correct']} | {stats['total']} | {stats['accuracy']*100:.2f}% |"
        )
    lines.extend(["", "## 5. Failures & Known Limitations", ""])
    if not report.failures:
        lines.append("- **0 outcome failures** on the 300-conversation eval harness under this provider.")
    else:
        lines.append(f"- **{len(report.failures)} failures observed:**")
        for f in report.failures[:25]:
            lines.append(
                f"  - `{f.conversation_id}` ({f.language}, {f.reason_code}): expected `{f.expected_action}`, got `{f.predicted_action}` ({f.details})"
            )
    lines.extend(
        [
            "",
            "- **Caveat:** `sample_conversations.jsonl` contains 130 unique turn sequences repeated across 300 rows and covers 5 of 10 brands. Production phrasing will be noisier; live Gemini evaluation with `GEMINI_API_KEY` is still required before production rollout.",
        ]
    )
    return "\n".join(lines) + "\n"
