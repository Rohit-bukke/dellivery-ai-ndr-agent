"""Idempotent seeding of the public hackathon judge demo account and synthetic showcase data.

Safety guarantees:
- Seeds ONLY `judge@dellivery.demo` with role `OPERATOR` (never `ADMIN`).
- Never modifies or overwrites any existing `ADMIN` account (e.g. `admin@dellivery.example`).
- Seeds ONLY clearly labeled synthetic demo records (`DEMOAWB...`, `DEMONDR...`, `synthetic_demo: True`).
- Never fabricates confirmed live TMS writebacks (`TMSAction` rows use `PENDING`, `UNKNOWN`, or `FAILED`
  with `live_tms_writeback: False`).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    BrandConfiguration,
    Conversation,
    Message,
    NDREvent,
    OpsUser,
    Shipment,
    ShipmentTimelineEvent,
    TMSAction,
)
from app.models.enums import (
    AgentState,
    ConversationChannel,
    ConversationStatus,
    IngestionSource,
    MessageDirection,
    MessageSenderType,
    NDRProcessingStatus,
    ShipmentStatus,
    TimelineActor,
    TMSActionState,
    TMSActionType,
)
from app.security.auth import hash_password
from app.security.hashing import compute_payload_hash, hash_pii_identifier

DEMO_JUDGE_EMAIL = "judge@dellivery.demo"
DEMO_JUDGE_NAME = "Hackathon Judge (Demo)"
DEMO_JUDGE_ROLE = "OPERATOR"


@dataclass
class DemoSeedSummary:
    judge_created: bool
    judge_email: str
    judge_role: str
    brands_created: int
    shipments_created: int
    ndr_events_created: int
    conversations_created: int
    messages_created: int
    tms_actions_created: int
    timeline_events_created: int


def seed_demo_judge_user(session: Session, *, password: str) -> bool:
    """Idempotently create the non-admin OPERATOR demo account. Returns True if newly created."""
    if not password or len(password) < 8:
        raise ValueError("DEMO_JUDGE_PASSWORD must be at least 8 characters.")

    existing = session.scalar(select(OpsUser).where(OpsUser.email == DEMO_JUDGE_EMAIL))
    if existing is not None:
        if existing.role != DEMO_JUDGE_ROLE:
            raise RuntimeError(
                f"Refusing to modify '{DEMO_JUDGE_EMAIL}': existing role is '{existing.role}', "
                f"expected '{DEMO_JUDGE_ROLE}'."
            )
        return False

    user = OpsUser(
        email=DEMO_JUDGE_EMAIL,
        full_name=DEMO_JUDGE_NAME,
        role=DEMO_JUDGE_ROLE,
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(user)
    session.flush()
    return True


def _get_or_create_demo_brand(
    session: Session,
    *,
    name: str,
    slug: str,
    default_language: str,
) -> tuple[BrandConfiguration, bool]:
    existing = session.scalar(select(BrandConfiguration).where(BrandConfiguration.slug == slug))
    if existing is not None:
        return existing, False
    brand = BrandConfiguration(
        brand_name=name,
        slug=slug,
        default_language=default_language,
        allow_prepaid_switch=True,
        allow_discounts=False,
        allow_refund_promises=False,
        max_reattempt_days=3,
        no_sunday_delivery=True,
        max_reminders=1,
        metadata_json={"synthetic_demo": True},
    )
    session.add(brand)
    session.flush()
    return brand, True


def _append_msg(
    session: Session,
    conv: Conversation,
    *,
    direction: MessageDirection,
    sender: MessageSenderType,
    content: str,
    lang: str | None,
    sent_at: datetime,
    token_count: int = 0,
    cost_inr: str = "0.0000",
    metadata: dict | None = None,
) -> None:
    session.add(
        Message(
            conversation_id=conv.id,
            direction=direction.value,
            sender_type=sender.value,
            content_redacted=content,
            detected_language=lang,
            token_count=token_count,
            cost_inr=Decimal(cost_inr),
            metadata_json={"synthetic_demo": True, **(metadata or {})},
            sent_at=sent_at,
        )
    )


def _append_evt(
    session: Session,
    *,
    shipment_id,
    ndr_event_id=None,
    tms_action_id=None,
    event_type: str,
    actor: TimelineActor,
    summary: str,
    occurred_at: datetime,
    details: dict | None = None,
) -> None:
    session.add(
        ShipmentTimelineEvent(
            shipment_id=shipment_id,
            ndr_event_id=ndr_event_id,
            tms_action_id=tms_action_id,
            event_type=event_type,
            actor=actor.value,
            summary=summary,
            details_json={"synthetic_demo": True, **(details or {})},
            occurred_at=occurred_at,
        )
    )


def seed_demo_data(session: Session, *, judge_password: str | None = None) -> DemoSeedSummary:
    """Idempotently seed the judge OPERATOR account and synthetic showcase records."""
    now = datetime.now(UTC).replace(microsecond=0)
    judge_created = False
    if judge_password:
        judge_created = seed_demo_judge_user(session, password=judge_password)

    brands_spec = [
        ("Demo Wear Co", "demo-wear-co", "hinglish"),
        ("Demo Audio Labs", "demo-audio-labs", "en"),
        ("Demo Skin Care", "demo-skin-care", "hi"),
        ("Demo Home Living", "demo-home-living", "ta"),
    ]
    brands: dict[str, BrandConfiguration] = {}
    brands_created = 0
    for name, slug, lang in brands_spec:
        brand, created = _get_or_create_demo_brand(session, name=name, slug=slug, default_language=lang)
        brands[slug] = brand
        if created:
            brands_created += 1

    shipments_created = 0
    ndr_created = 0
    convs_created = 0
    msgs_created = 0
    actions_created = 0
    events_created = 0

    def _create_shipment_and_ndr(
        *,
        idx: int,
        brand_slug: str,
        reason_code: str,
        remark: str,
        attempt_no: int,
        cod_amount: str,
        city: str,
        pincode: str,
        preferred_language: str | None,
        ship_status: ShipmentStatus,
        ndr_status: NDRProcessingStatus,
        opted_out: bool = False,
        item_name: str = "Demo Apparel Item",
    ) -> tuple[Shipment, NDREvent, bool]:
        awb = f"DEMOAWB100{idx:02d}"
        ndr_id = f"DEMONDR100{idx:02d}"
        existing = session.scalar(select(Shipment).where(Shipment.awb == awb))
        if existing is not None:
            existing_ndr = session.scalar(select(NDREvent).where(NDREvent.ndr_id == ndr_id))
            assert existing_ndr is not None
            return existing, existing_ndr, False

        phone = f"90000001{idx:02d}"
        attempted_at = now - timedelta(hours=6 + idx)
        ship = Shipment(
            awb=awb,
            brand_id=brands[brand_slug].id,
            payment_mode="COD",
            cod_amount=Decimal(cod_amount),
            current_status=ship_status.value,
            attempt_count=attempt_no,
            customer_name=f"Synthetic Demo Customer {idx}",
            customer_phone=phone,
            customer_phone_hash=hash_pii_identifier(phone),
            preferred_language=preferred_language,
            opted_out=opted_out,
            opted_out_at=(now - timedelta(hours=2)) if opted_out else None,
            address_line1=f"[DEMO] {idx}01 Example Test Street",
            address_landmark="[DEMO] Sample Landmark",
            address_city=city,
            address_pincode=pincode,
            items_json=[{"sku": f"DEMOSKU{idx:03d}", "name": item_name, "qty": 1}],
            latest_ndr_at=attempted_at,
        )
        session.add(ship)
        session.flush()
        ndr = NDREvent(
            ndr_id=ndr_id,
            shipment_id=ship.id,
            reason_code=reason_code,
            courier_remark=f"[DEMO] {remark}",
            attempt_no=attempt_no,
            attempted_at=attempted_at,
            ingestion_source=IngestionSource.MANUAL.value,
            processing_status=ndr_status.value,
            raw_payload_redacted={
                "synthetic_demo": True,
                "ndr_id": ndr_id,
                "awb": awb,
                "reason_code": reason_code,
                "note": "Synthetic record for hackathon judge evaluation",
            },
        )
        session.add(ndr)
        session.flush()
        _append_evt(
            session,
            shipment_id=ship.id,
            ndr_event_id=ndr.id,
            event_type="NDR_EVENT_INGESTED",
            actor=TimelineActor.SYSTEM,
            summary=f"[DEMO] Seeded synthetic NDR {ndr_id} ({reason_code}, attempt {attempt_no}).",
            occurred_at=attempted_at,
            details={"ndr_id": ndr_id, "reason_code": reason_code},
        )
        return ship, ndr, True

    # 1. Hinglish reattempt — RESOLVED conversation, TMS action PENDING (no fake live confirmation)
    s1, n1, c1_new = _create_shipment_and_ndr(
        idx=1, brand_slug="demo-wear-co", reason_code="CUSTOMER_NOT_REACHABLE",
        remark="Phone switched off, no answer at door", attempt_no=1, cod_amount="799.00",
        city="Mumbai", pincode="400013", preferred_language=None,
        ship_status=ShipmentStatus.NDR_OPEN, ndr_status=NDRProcessingStatus.IN_PROGRESS,
        item_name="Demo Kurta",
    )
    if c1_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=5)
        conv = Conversation(
            shipment_id=s1.id, ndr_event_id=n1.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.RESOLVED.value, agent_state=AgentState.RESOLVED.value,
            detected_language="hinglish", ai_provider="mock", last_intent="CONFIRM",
            last_decision="DEMO_PENDING_MOCK_TMS", resolved_outcome="reattempt",
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=12),
            resolved_at=t0 + timedelta(minutes=14), total_cost_inr=Decimal("0.0000"),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"Hi! Order {s1.awb} ki delivery ke waqt aapse contact nahi ho paya. Kab re-attempt karein (aaj se 3 din tak, Sunday nahi — subah/dopahar/shaam)?",
                    lang="hinglish", sent_at=t0)
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="Main ghar pe nahi tha, parso subah theek hai", lang="hinglish", sent_at=t0 + timedelta(minutes=6))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="Please confirm karein: re-attempt morning slot mein. Confirm karne ke liye 'Haan sahi hai' likhein.",
                    lang="hinglish", sent_at=t0 + timedelta(minutes=7))
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="Haan sahi hai", lang="hinglish", sent_at=t0 + timedelta(minutes=12))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="[DEMO] Confirmation mil gayi hai; mock TMS sync pending hai (no live writeback executed).",
                    lang="hinglish", sent_at=t0 + timedelta(minutes=14))
        msgs_created += 5
        payload = {"slot": "morning", "day_offset": 2, "synthetic_demo": True}
        act = TMSAction(
            shipment_id=s1.id, ndr_event_id=n1.id, conversation_id=conv.id,
            action_type=TMSActionType.REATTEMPT.value, state=TMSActionState.PENDING.value,
            idempotency_key="demo_idem_reattempt_10001", payload_hash=compute_payload_hash(payload),
            request_payload_redacted=payload,
            response_payload_redacted={"synthetic_demo": True, "live_tms_writeback": False},
            attempt_count=0,
        )
        session.add(act)
        session.flush()
        actions_created += 1
        _append_evt(session, shipment_id=s1.id, ndr_event_id=n1.id, tms_action_id=act.id,
                    event_type="TMS_ACTION_PENDING", actor=TimelineActor.SYSTEM,
                    summary="[DEMO] Reattempt action persisted as PENDING (mock only; live TMS unverified).",
                    occurred_at=t0 + timedelta(minutes=14))
        events_created += 1

    # 2. English ADDRESS_ISSUE — invalid 5-digit pincode rejected during validation
    s2, n2, c2_new = _create_shipment_and_ndr(
        idx=2, brand_slug="demo-audio-labs", reason_code="ADDRESS_ISSUE",
        remark="Pincode mismatch", attempt_no=2, cod_amount="1499.00",
        city="Pune", pincode="411021", preferred_language="en",
        ship_status=ShipmentStatus.NDR_OPEN, ndr_status=NDRProcessingStatus.IN_PROGRESS,
        item_name="Demo Wireless Earbuds",
    )
    if c2_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=4)
        conv = Conversation(
            shipment_id=s2.id, ndr_event_id=n2.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.WAITING_CUSTOMER.value, agent_state=AgentState.COLLECTING_INFO.value,
            detected_language="en", ai_provider="mock", last_intent="ADDRESS_UPDATE",
            last_decision="REJECTED_INVALID_PINCODE",
            validation_errors_json=["INVALID_PINCODE_FORMAT:41102"],
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=4),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"Hi! We could not locate the address for order {s2.awb}. Please share house/flat number, landmark, and 6-digit pincode.",
                    lang="en", sent_at=t0)
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="Address is [ADDRESS_REDACTED], pincode 41102", lang="en", sent_at=t0 + timedelta(minutes=4))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="The pincode '41102' is invalid. Please share a valid 6-digit serviceable pincode.",
                    lang="en", sent_at=t0 + timedelta(minutes=4, seconds=5))
        msgs_created += 3
        _append_evt(session, shipment_id=s2.id, ndr_event_id=n2.id,
                    event_type="VALIDATION_FAILED", actor=TimelineActor.SYSTEM,
                    summary="[DEMO] Rejected truncated 5-digit pincode '41102' before TMS write.",
                    occurred_at=t0 + timedelta(minutes=4, seconds=5))
        events_created += 1

    # 3. Tamil FUTURE_DELIVERY_REQUESTED — AWAITING_CONFIRMATION
    s3, n3, c3_new = _create_shipment_and_ndr(
        idx=3, brand_slug="demo-home-living", reason_code="FUTURE_DELIVERY_REQUESTED",
        remark="Customer asked to come later", attempt_no=1, cod_amount="1199.00",
        city="Chennai", pincode="600020", preferred_language="ta",
        ship_status=ShipmentStatus.NDR_OPEN, ndr_status=NDRProcessingStatus.IN_PROGRESS,
        item_name="Demo Pillow",
    )
    if c3_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=3, minutes=30)
        conv = Conversation(
            shipment_id=s3.id, ndr_event_id=n3.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.WAITING_CUSTOMER.value, agent_state=AgentState.AWAITING_CONFIRMATION.value,
            detected_language="ta", ai_provider="mock", last_intent="REATTEMPT",
            last_decision="AWAITING_CONFIRMATION_REATTEMPT",
            pending_action_type=TMSActionType.REATTEMPT.value,
            pending_payload_json={"slot": "evening", "day_offset": 1, "synthetic_demo": True},
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=5),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"வணக்கம்! ஆர்டர் {s3.awb} எப்போது மீண்டும் முயற்சிக்கலாம் (3 நாட்களுக்குள், ஞாயிறு தவிர — காலை/மதியம்/மாலை)?",
                    lang="ta", sent_at=t0)
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="ஆம் வேண்டும். நாளை மாலை வாருங்கள்.", lang="ta", sent_at=t0 + timedelta(minutes=5))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="தயவுசெய்து உறுதிப்படுத்தவும்: நாளை மாலை மீண்டும் விநியோகம். உறுதிசெய்ய 'ஆம்' என அனுப்பவும்.",
                    lang="ta", sent_at=t0 + timedelta(minutes=5, seconds=3))
        msgs_created += 3
        _append_evt(session, shipment_id=s3.id, ndr_event_id=n3.id,
                    event_type="VALIDATION_COMPLETED", actor=TimelineActor.SYSTEM,
                    summary="[DEMO] Tamil slot validated; awaiting explicit customer confirmation.",
                    occurred_at=t0 + timedelta(minutes=5, seconds=3))
        events_created += 1

    # 4. Hindi COD_NOT_READY — UNKNOWN TMSAction (simulated lost response for reconciliation showcase)
    s4, n4, c4_new = _create_shipment_and_ndr(
        idx=4, brand_slug="demo-skin-care", reason_code="COD_NOT_READY",
        remark="Customer did not have cash", attempt_no=1, cod_amount="549.00",
        city="Lucknow", pincode="226010", preferred_language="hi",
        ship_status=ShipmentStatus.NDR_OPEN, ndr_status=NDRProcessingStatus.IN_PROGRESS,
        item_name="Demo Face Wash",
    )
    if c4_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=3)
        conv = Conversation(
            shipment_id=s4.id, ndr_event_id=n4.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.OPEN.value, agent_state=AgentState.ESCALATED.value,
            detected_language="hi", ai_provider="mock", last_intent="CONFIRM",
            last_decision="ACTION_UNCONFIRMED_ESCALATED",
            escalation_reason="TMS_ACTION_UNKNOWN_DEMO_LOST_RESPONSE",
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=8),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"नमस्ते! COD ऑर्डर {s4.awb} के लिए नकद उपलब्ध नहीं था। क्या आप ऑनलाइन भुगतान लिंक चाहेंगे?",
                    lang="hi", sent_at=t0)
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="हाँ, ऑनलाइन भुगतान लिंक भेज दीजिए।", lang="hi", sent_at=t0 + timedelta(minutes=5))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="हमें आपकी पुष्टि मिल गई है। हमारी टीम डिलीवरी सिस्टम में स्थिति की जांच कर रही है (no false confirmation).",
                    lang="hi", sent_at=t0 + timedelta(minutes=8))
        msgs_created += 3
        payload = {"send_sms": True, "synthetic_demo": True}
        act = TMSAction(
            shipment_id=s4.id, ndr_event_id=n4.id, conversation_id=conv.id,
            action_type=TMSActionType.PREPAID_LINK.value, state=TMSActionState.UNKNOWN.value,
            idempotency_key="demo_idem_prepaid_10004", payload_hash=compute_payload_hash(payload),
            request_payload_redacted=payload,
            response_payload_redacted={"synthetic_demo": True, "live_tms_writeback": False},
            attempt_count=1, last_http_status=504, error_code="TMS_AMBIGUOUS_OUTCOME",
            error_message="[DEMO] Simulated 504 timeout after write; reconcile before retrying.",
        )
        session.add(act)
        session.flush()
        actions_created += 1
        _append_evt(session, shipment_id=s4.id, ndr_event_id=n4.id, tms_action_id=act.id,
                    event_type="TMS_ACTION_UNKNOWN", actor=TimelineActor.TMS,
                    summary="[DEMO] Simulated ambiguous 504 outcome — requires reconciliation before retry.",
                    occurred_at=t0 + timedelta(minutes=8))
        events_created += 1

    # 5. English CUSTOMER_REFUSED — FAILED TMSAction, ESCALATED cleanly
    s5, n5, c5_new = _create_shipment_and_ndr(
        idx=5, brand_slug="demo-audio-labs", reason_code="CUSTOMER_REFUSED",
        remark="Customer says not ordered", attempt_no=2, cod_amount="1599.00",
        city="Hyderabad", pincode="500001", preferred_language="en",
        ship_status=ShipmentStatus.ESCALATED, ndr_status=NDRProcessingStatus.ESCALATED,
        item_name="Demo Trimmer",
    )
    if c5_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=2, minutes=45)
        conv = Conversation(
            shipment_id=s5.id, ndr_event_id=n5.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.OPEN.value, agent_state=AgentState.ESCALATED.value,
            detected_language="en", ai_provider="mock", last_intent="RTO",
            last_decision="ACTION_FAILED_ESCALATED", escalation_reason="TMS_SERVER_ERROR",
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=9),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="I never ordered this. Cancel it.", lang="en", sent_at=t0 + timedelta(minutes=3))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content="We could not complete this RTO update automatically right now. Our ops team has been notified.",
                    lang="en", sent_at=t0 + timedelta(minutes=9))
        msgs_created += 2
        payload = {"reason": "CUSTOMER_REFUSED", "synthetic_demo": True}
        act = TMSAction(
            shipment_id=s5.id, ndr_event_id=n5.id, conversation_id=conv.id,
            action_type=TMSActionType.MARK_RTO.value, state=TMSActionState.FAILED.value,
            idempotency_key="demo_idem_rto_10005", payload_hash=compute_payload_hash(payload),
            request_payload_redacted=payload,
            response_payload_redacted={"synthetic_demo": True, "live_tms_writeback": False},
            attempt_count=4, last_http_status=500, error_code="TMS_SERVER_ERROR",
            error_message="[DEMO] Simulated HTTP 500 retry exhaustion (no false success sent).",
        )
        session.add(act)
        session.flush()
        actions_created += 1
        _append_evt(session, shipment_id=s5.id, ndr_event_id=n5.id, tms_action_id=act.id,
                    event_type="TMS_ACTION_FAILED", actor=TimelineActor.TMS,
                    summary="[DEMO] Simulated exhausted 500 retries; escalated without false confirmation.",
                    occurred_at=t0 + timedelta(minutes=9))
        events_created += 1

    # 6. Pre-LLM STOP Opt-Out
    s6, n6, c6_new = _create_shipment_and_ndr(
        idx=6, brand_slug="demo-wear-co", reason_code="CUSTOMER_NOT_REACHABLE",
        remark="Phone switched off, no answer at door", attempt_no=1, cod_amount="499.00",
        city="Bengaluru", pincode="560038", preferred_language="en",
        ship_status=ShipmentStatus.OPTED_OUT, ndr_status=NDRProcessingStatus.OPTED_OUT,
        opted_out=True, item_name="Demo T-Shirt",
    )
    if c6_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=2, minutes=15)
        conv = Conversation(
            shipment_id=s6.id, ndr_event_id=n6.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.OPTED_OUT.value, agent_state=AgentState.OPTED_OUT.value,
            detected_language="en", ai_provider="mock", last_intent="OPT_OUT",
            last_decision="OPT_OUT", resolved_outcome="opt_out",
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=2),
            closed_at=t0 + timedelta(minutes=2),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="STOP", lang="en", sent_at=t0 + timedelta(minutes=2))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.SYSTEM,
                    content="Understood. You have been opted out and will not receive any further messages from us.",
                    lang="en", sent_at=t0 + timedelta(minutes=2))
        msgs_created += 2
        _append_evt(session, shipment_id=s6.id, ndr_event_id=n6.id,
                    event_type="CUSTOMER_OPTED_OUT", actor=TimelineActor.CUSTOMER,
                    summary="[DEMO] Detected STOP before LLM call; outbound messaging blocked.",
                    occurred_at=t0 + timedelta(minutes=2))
        events_created += 1

    # 7. Active HUMAN_TAKEOVER thread (AI paused, distinct operator reply bubble)
    s7, n7, c7_new = _create_shipment_and_ndr(
        idx=7, brand_slug="demo-wear-co", reason_code="ADDRESS_ISSUE",
        remark="Could not locate, landmark needed", attempt_no=2, cod_amount="899.00",
        city="Delhi", pincode="110033", preferred_language="hinglish",
        ship_status=ShipmentStatus.NDR_OPEN, ndr_status=NDRProcessingStatus.IN_PROGRESS,
        item_name="Demo Shirt",
    )
    if c7_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=1, minutes=45)
        conv = Conversation(
            shipment_id=s7.id, ndr_event_id=n7.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.HUMAN_TAKEOVER.value, agent_state=AgentState.HUMAN_TAKEOVER.value,
            detected_language="hinglish", ai_provider="mock", last_intent="ABUSE",
            last_decision="HUMAN_TAKEOVER", taken_over_by="ops-lead@dellivery.demo",
            taken_over_at=t0 + timedelta(minutes=10),
            first_contacted_at=t0, last_customer_message_at=t0 + timedelta(minutes=6),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.INBOUND, sender=MessageSenderType.CUSTOMER,
                    content="Baar baar message mat karo, mujhe ek agent se baat karni hai.", lang="hinglish", sent_at=t0 + timedelta(minutes=6))
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.HUMAN_AGENT,
                    content="[DEMO Operator] Hello, I am from the NDR desk taking over this thread directly to help you.",
                    lang="en", sent_at=t0 + timedelta(minutes=11), metadata={"operator": "ops-lead@dellivery.demo"})
        msgs_created += 2
        _append_evt(session, shipment_id=s7.id, ndr_event_id=n7.id,
                    event_type="HUMAN_TAKEOVER_STARTED", actor=TimelineActor.HUMAN_AGENT,
                    summary="[DEMO] AI paused; operator 'ops-lead@dellivery.demo' took over conversation.",
                    occurred_at=t0 + timedelta(minutes=10))
        events_created += 1

    # 8. No-reply escalated after 1 reminder
    s8, n8, c8_new = _create_shipment_and_ndr(
        idx=8, brand_slug="demo-skin-care", reason_code="CUSTOMER_NOT_REACHABLE",
        remark="Phone switched off, no answer at door", attempt_no=1, cod_amount="399.00",
        city="Jaipur", pincode="302001", preferred_language="hi",
        ship_status=ShipmentStatus.ESCALATED, ndr_status=NDRProcessingStatus.ESCALATED,
        item_name="Demo Lipstick",
    )
    if c8_new:
        shipments_created += 1
        ndr_created += 1
        events_created += 1
        t0 = now - timedelta(hours=4, minutes=30)
        conv = Conversation(
            shipment_id=s8.id, ndr_event_id=n8.id, channel=ConversationChannel.WHATSAPP.value,
            status=ConversationStatus.CLOSED.value, agent_state=AgentState.ESCALATED.value,
            detected_language="hi", ai_provider="mock", reminder_count=1,
            last_decision="ESCALATED_NO_REPLY", escalation_reason="NO_REPLY_AFTER_REMINDER",
            first_contacted_at=t0, closed_at=t0 + timedelta(hours=2),
        )
        session.add(conv)
        session.flush()
        convs_created += 1
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"नमस्ते! ऑर्डर {s8.awb} की डिलीवरी नहीं हो सकी। कृपया नया समय चुनें।",
                    lang="hi", sent_at=t0)
        _append_msg(session, conv, direction=MessageDirection.OUTBOUND, sender=MessageSenderType.AI_AGENT,
                    content=f"अनुस्मारक: ऑर्डर {s8.awb} के लिए आपके निर्देश की प्रतीक्षा है।",
                    lang="hi", sent_at=t0 + timedelta(hours=1))
        msgs_created += 2
        _append_evt(session, shipment_id=s8.id, ndr_event_id=n8.id,
                    event_type="REMINDER_SENT", actor=TimelineActor.AI_AGENT,
                    summary="[DEMO] Sent reminder #1 (max_reminders=1).",
                    occurred_at=t0 + timedelta(hours=1))
        _append_evt(session, shipment_id=s8.id, ndr_event_id=n8.id,
                    event_type="CONVERSATION_ESCALATED", actor=TimelineActor.SYSTEM,
                    summary="[DEMO] Escalated after no reply following 1 reminder.",
                    occurred_at=t0 + timedelta(hours=2))
        events_created += 2

    # 9 & 10. Uncontacted NDR_OPEN shipments so judges can test "Start AI Conversation" live
    for idx, slug, reason, remark, amt, city, pin, lang, item in (
        (9, "demo-audio-labs", "COD_NOT_READY", "Customer did not have cash", "999.00", "Bengaluru", "560001", "en", "Demo Headphones"),
        (10, "demo-home-living", "FUTURE_DELIVERY_REQUESTED", "Customer asked to come later", "649.00", "Patna", "800012", None, "Demo Cushion"),
    ):
        _s, _n, created = _create_shipment_and_ndr(
            idx=idx, brand_slug=slug, reason_code=reason, remark=remark,
            attempt_no=1, cod_amount=amt, city=city, pincode=pin,
            preferred_language=lang, ship_status=ShipmentStatus.NDR_OPEN,
            ndr_status=NDRProcessingStatus.NEW, item_name=item,
        )
        if created:
            shipments_created += 1
            ndr_created += 1
            events_created += 1

    session.commit()
    return DemoSeedSummary(
        judge_created=judge_created,
        judge_email=DEMO_JUDGE_EMAIL,
        judge_role=DEMO_JUDGE_ROLE,
        brands_created=brands_created,
        shipments_created=shipments_created,
        ndr_events_created=ndr_created,
        conversations_created=convs_created,
        messages_created=msgs_created,
        tms_actions_created=actions_created,
        timeline_events_created=events_created,
    )


def run_cli_seed_demo() -> int:
    password = os.getenv("DEMO_JUDGE_PASSWORD", "")
    if not password:
        print("Error: DEMO_JUDGE_PASSWORD must be set in environment.", file=sys.stderr)
        return 1
    from app.core.database import get_session_factory

    with get_session_factory()() as session:
        summary = seed_demo_data(session, judge_password=password)
    print(f"Demo seed complete: {summary}")
    return 0
