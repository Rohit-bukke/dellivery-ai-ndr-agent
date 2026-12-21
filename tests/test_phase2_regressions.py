"""Regression tests for Phase 2 conversation agent, guardrails, Gemini HTTP contract, and brand policy."""

from __future__ import annotations

import json
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy.orm import Session

from app.integrations.llm.contracts import IntentExtractionInput
from app.integrations.llm.gemini_provider import GeminiLLMProvider
from app.integrations.llm.mock_provider import MockLLMProvider
from app.models import BrandConfiguration, NDREvent, Shipment
from app.models.enums import AgentState
from app.services import templates
from app.services.conversation_engine import ConversationEngine
from app.services.guardrails import (
    detect_confirmation,
    detect_opt_out,
    detect_rto_intent,
    extract_address_fields,
    extract_schedule_fields,
)

MONDAY_REF = date(2026, 12, 21)


def _create_test_ndr(
    db: Session,
    *,
    awb: str,
    reason_code: str = "CUSTOMER_NOT_REACHABLE",
    preferred_language: str | None = "en",
    brand_kwargs: dict | None = None,
) -> NDREvent:
    brand_name = f"Brand {awb}"
    brand = BrandConfiguration(
        brand_name=brand_name,
        slug=brand_name.lower().replace(" ", "-"),
        **(brand_kwargs or {}),
    )
    db.add(brand)
    db.flush()
    ship = Shipment(
        awb=awb,
        brand_id=brand.id,
        customer_name="Rohan Example",
        customer_phone="9876543210",
        customer_phone_hash=f"hash_{awb}",
        preferred_language=preferred_language,
        payment_mode="COD",
        cod_amount=699,
        address_line1="44 Hidden Street, Sector 9",
        address_landmark="Old Gate",
        address_city="Pune",
        address_pincode="411001",
    )
    db.add(ship)
    db.flush()
    from datetime import UTC, datetime

    ndr = NDREvent(
        ndr_id=f"NDR_{awb}",
        shipment_id=ship.id,
        reason_code=reason_code,
        courier_remark="Test delivery remark",
        attempt_no=1,
        attempted_at=datetime.now(UTC),
    )
    db.add(ndr)
    db.commit()
    return ndr


@pytest.mark.parametrize(
    ("text", "expected_offset", "expected_slot", "expected_sunday"),
    [
        ("Can you deliver on Thursday evening?", 3, "evening", False),
        ("24th December morning", 3, "morning", False),
        ("tomorrow after 5", 1, "evening", False),
        ("kal shyam ko bhej dena bhai", 1, "evening", False),
        ("I was at the bus stop, send tomorrow morning", 1, "morning", False),
        ("2 pm tomorrow please", 1, "afternoon", False),
        ("deliver on Sunday morning", 6, "morning", True),
    ],
)
def test_schedule_extraction_regressions(
    text: str,
    expected_offset: int,
    expected_slot: str,
    expected_sunday: bool,
) -> None:
    day_offset, slot, mentions_sunday = extract_schedule_fields(text, reference_date=MONDAY_REF)
    assert day_offset == expected_offset
    assert slot == expected_slot
    assert mentions_sunday is expected_sunday


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "please stop",
        "Don't call or text me again",
        "stop messaging me",
        "stop bhejna band karo",
        "மறுபடி அழைக்க வேண்டாம்",
    ],
)
def test_opt_out_true_positives(text: str) -> None:
    assert detect_opt_out(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "I was at the bus stop, send tomorrow morning",
        "bus stop ke paas, kal subah bhejo",
        "near the metro stop, deliver evening",
    ],
)
def test_opt_out_false_positives_blocked(text: str) -> None:
    assert detect_opt_out(text) is False


def test_tamil_confirmation_and_rto_paraphrases() -> None:
    assert detect_confirmation("ஆமாம்") is True
    assert detect_confirmation("ஆமாம், சரி") is True
    assert detect_rto_intent("not interested anymore, take it back") is True
    assert detect_rto_intent("mujhe yeh order nahi lena") is True


def test_address_with_inline_landmark_does_not_reask_landmark(db_session: Session) -> None:
    extracted = extract_address_fields("12 MG Road, opp SBI bank, Pune 411001")
    assert extracted.line1 == "12 MG Road"
    assert extracted.landmark == "SBI bank"
    assert extracted.pincode == "411001"

    ndr = _create_test_ndr(db_session, awb="REGAWB_ADDR", reason_code="ADDRESS_ISSUE")
    engine = ConversationEngine(db_session, MockLLMProvider())
    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    turn = engine.process_customer_message(
        start.conversation_id,
        "12 MG Road, opp SBI bank, Pune 411001",
        reference_date=MONDAY_REF,
    )
    assert turn.agent_state == AgentState.AWAITING_CONFIRMATION.value
    assert "SBI bank" in turn.outbound_messages[0]
    assert "please also share" not in turn.outbound_messages[0].lower()


def test_all_five_reason_greetings_are_distinct_and_future_is_accurate() -> None:
    reasons = [
        "CUSTOMER_NOT_REACHABLE",
        "ADDRESS_ISSUE",
        "FUTURE_DELIVERY_REQUESTED",
        "CUSTOMER_REFUSED",
        "COD_NOT_READY",
    ]
    for lang in ("en", "hi", "hinglish", "ta"):
        rendered = {r: templates.greeting_message("AWB123", r, lang) for r in reasons}
        assert len(set(rendered.values())) == 5, f"Greetings must be distinct for {lang}"

    future_en = templates.greeting_message("AWB123", "FUTURE_DELIVERY_REQUESTED", "en").lower()
    assert "couldn't reach" not in future_en
    assert "missed you" not in future_en


def test_post_resolved_followup_does_not_restart_slot_collection(db_session: Session) -> None:
    ndr = _create_test_ndr(db_session, awb="REGAWB_POST", reason_code="FUTURE_DELIVERY_REQUESTED")
    engine = ConversationEngine(db_session, MockLLMProvider())
    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    t1 = engine.process_customer_message(
        start.conversation_id,
        "Can you deliver on Thursday evening?",
        reference_date=MONDAY_REF,
    )
    assert t1.agent_state == AgentState.AWAITING_CONFIRMATION.value
    t2 = engine.process_customer_message(
        start.conversation_id,
        "Yes, correct",
        reference_date=MONDAY_REF,
    )
    assert t2.agent_state == AgentState.RESOLVED.value

    followup = engine.process_customer_message(
        start.conversation_id,
        "Thanks! What slot did you record?",
        reference_date=MONDAY_REF,
    )
    assert followup.agent_state == AgentState.RESOLVED.value
    assert followup.decision == "POST_RESOLVED_FOLLOWUP"
    assert "already recorded" in followup.outbound_messages[0].lower()


def test_tamil_yes_and_hindi_replies_preserved(db_session: Session) -> None:
    ndr_ta = _create_test_ndr(db_session, awb="REGAWB_TA", preferred_language="ta")
    engine = ConversationEngine(db_session, MockLLMProvider())
    s_ta = engine.start_conversation(ndr_id=ndr_ta.ndr_id)
    assert any("\u0B80" <= ch <= "\u0BFF" for ch in s_ta.outbound_messages[0])
    t1 = engine.process_customer_message(
        s_ta.conversation_id,
        "நாளை காலை அனுப்புங்கள்",
        reference_date=MONDAY_REF,
    )
    assert t1.agent_state == AgentState.AWAITING_CONFIRMATION.value
    assert any("\u0B80" <= ch <= "\u0BFF" for ch in t1.outbound_messages[0])
    t2 = engine.process_customer_message(
        s_ta.conversation_id,
        "ஆமாம்",
        reference_date=MONDAY_REF,
    )
    assert t2.agent_state == AgentState.RESOLVED.value

    ndr_hi = _create_test_ndr(db_session, awb="REGAWB_HI", preferred_language="hi")
    s_hi = engine.start_conversation(ndr_id=ndr_hi.ndr_id)
    assert any("\u0900" <= ch <= "\u097F" for ch in s_hi.outbound_messages[0])


def test_bus_stop_does_not_opt_out_and_please_stop_opts_out(db_session: Session) -> None:
    ndr1 = _create_test_ndr(db_session, awb="REGAWB_BUS")
    engine = ConversationEngine(db_session, MockLLMProvider())
    s1 = engine.start_conversation(ndr_id=ndr1.ndr_id)
    t1 = engine.process_customer_message(
        s1.conversation_id,
        "I was at the bus stop, send tomorrow morning",
        reference_date=MONDAY_REF,
    )
    assert t1.agent_state == AgentState.AWAITING_CONFIRMATION.value
    assert t1.decision == "AWAITING_CONFIRMATION_REATTEMPT"

    ndr2 = _create_test_ndr(db_session, awb="REGAWB_STOP")
    s2 = engine.start_conversation(ndr_id=ndr2.ndr_id)
    t2 = engine.process_customer_message(s2.conversation_id, "please stop", reference_date=MONDAY_REF)
    assert t2.agent_state == AgentState.OPTED_OUT.value
    assert t2.llm_called is False


def test_gemini_request_captures_masked_pii_header_auth_date_and_fallback(db_session: Session) -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if len(captured) == 1:
            # First call returns 429 to verify bounded retry without 500.
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        payload = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "text": json.dumps(
                                    {
                                        "intent": "REATTEMPT",
                                        "confidence": 0.96,
                                        "delivery_date": (MONDAY_REF + timedelta(days=3)).isoformat(),
                                        "day_offset": 3,
                                        "slot": "evening",
                                        "wants_prepaid": False,
                                        "wants_rto": False,
                                        "mentions_sunday": False,
                                    }
                                )
                            }
                        ]
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 40},
        }
        return httpx.Response(200, json=payload)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    provider = GeminiLLMProvider(
        api_key="test-fake-gemini-key",
        model="gemini-3.8-flash",
        max_retries=2,
        retry_base_delay_seconds=0.0,
        http_client=http,
        sleeper=lambda _s: None,
    )
    ndr = _create_test_ndr(db_session, awb="REGAWB_GEM")
    engine = ConversationEngine(db_session, provider)
    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    turn = engine.process_customer_message(
        start.conversation_id,
        "Call Rohan Example on 9876543210, 44 Hidden Street, Sector 9 — Thursday evening please",
        reference_date=MONDAY_REF,
    )
    assert turn.agent_state == AgentState.AWAITING_CONFIRMATION.value
    assert len(captured) == 2
    req = captured[1]
    # Header auth (never query string key).
    assert req.headers.get("x-goog-api-key") == "test-fake-gemini-key"
    assert "key=" not in str(req.url)
    # Outgoing body must include today's date, strict responseSchema, and NO raw PII.
    body_raw = req.content.decode("utf-8")
    assert MONDAY_REF.isoformat() in body_raw
    assert "responseSchema" in body_raw
    assert "Rohan Example" not in body_raw
    assert "9876543210" not in body_raw
    assert "44 Hidden Street" not in body_raw

    # Exhausted timeout/500 must fall back safely (zero 500s).
    def failing_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    failing_provider = GeminiLLMProvider(
        api_key="test-fake-gemini-key",
        max_retries=1,
        retry_base_delay_seconds=0.0,
        http_client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
        sleeper=lambda _s: None,
    )
    fb_result = failing_provider.extract_intent(
        IntentExtractionInput(
            redacted_text="not interested anymore, take it back",
            reason_code="CUSTOMER_REFUSED",
            language="en",
            agent_state="COLLECTING_INFO",
            reference_date=MONDAY_REF.isoformat(),
        )
    )
    assert fb_result.provider_name == "gemini_fallback"
    assert fb_result.intent == "RTO"


def test_brand_policy_enforces_allowed_actions_languages_and_tone(db_session: Session) -> None:
    ndr = _create_test_ndr(
        db_session,
        awb="REGAWB_BRAND",
        preferred_language="ta",
        brand_kwargs={
            "default_language": "en",
            "allowed_languages": ["en", "hinglish"],
            "allowed_actions": ["REATTEMPT"],
            "allow_prepaid_switch": False,
            "tone": "professional",
        },
    )
    engine = ConversationEngine(db_session, MockLLMProvider())
    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    assert start.language == "en"
    assert start.outbound_messages[0].startswith("Hello,")
    # Disallowed action (RTO) must be rejected cleanly with allowed alternatives.
    rto_turn = engine.process_customer_message(
        start.conversation_id,
        "not interested anymore, take it back",
        reference_date=MONDAY_REF,
    )
    assert rto_turn.decision == "ACTION_NOT_ALLOWED_BY_BRAND"
    assert "reattempt" in rto_turn.outbound_messages[0].lower()
