"""Phase 4 integration tests: conversation engine -> idempotent TMS writeback, lost response, concurrency, timelines."""

from __future__ import annotations

import threading
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from app.integrations.llm.mock_provider import MockLLMProvider
from app.integrations.tms.mock_client import MockTMSClient
from app.models import NDREvent, Shipment, ShipmentTimelineEvent, TMSAction
from app.models.enums import AgentState, ShipmentStatus, TMSActionState
from app.services.conversation_engine import ConversationEngine
from app.services.guardrails import check_reply_policy
from app.services.tms_action_service import TMSActionService
from tests.conftest import MONDAY_REF


def test_full_conversation_to_confirmed_reattempt_and_timeline(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    action_svc = TMSActionService(seeded_db, tms_client)
    engine = ConversationEngine(seeded_db, MockLLMProvider(), action_service=action_svc)

    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    turn1 = engine.process_customer_message(
        start.conversation_id,
        "Sorry I missed the call. Please come tomorrow evening.",
        reference_date=MONDAY_REF,
    )
    assert turn1.agent_state == AgentState.AWAITING_CONFIRMATION.value
    assert turn1.action_confirmed is False
    # No TMS write sent before customer confirmation!
    assert mock_tms_app.state.store.mutation_write_count == 0

    turn2 = engine.process_customer_message(
        start.conversation_id,
        "Yes, correct",
        reference_date=MONDAY_REF,
    )
    assert turn2.agent_state == AgentState.RESOLVED.value
    assert turn2.action_confirmed is True
    assert turn2.tms_action_state == TMSActionState.CONFIRMED.value
    assert mock_tms_app.state.store.mutation_write_count == 1

    timeline_types = {
        e.event_type
        for e in seeded_db.query(ShipmentTimelineEvent)
        .filter_by(shipment_id=ndr.shipment_id)
        .all()
    }
    expected_events = {
        "NDR_EVENT_INGESTED",
        "CONVERSATION_STARTED",
        "CUSTOMER_RESPONSE_RECEIVED",
        "INTENT_EXTRACTED",
        "VALIDATION_COMPLETED",
        "CUSTOMER_CONFIRMATION_RECEIVED",
        "TMS_ACTION_PENDING",
        "TMS_ACTION_CONFIRMED",
    }
    assert expected_events.issubset(timeline_types)


def test_lost_response_reconciles_safely_without_duplicate_write_or_false_success(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_http,
    mock_tms_app,
) -> None:
    mock_tms_http.post("/mock/v1/_admin/faults", json={"drop_next_n_after_write": 1})
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    action_svc = TMSActionService(seeded_db, tms_client)
    engine = ConversationEngine(seeded_db, MockLLMProvider(), action_service=action_svc)

    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    engine.process_customer_message(
        start.conversation_id,
        "parso subah theek hai",
        reference_date=MONDAY_REF,
    )
    done = engine.process_customer_message(
        start.conversation_id,
        "Haan sahi hai",
        reference_date=MONDAY_REF,
    )
    # Initial POST got 504 after remote commit -> engine reconciled read-only -> CONFIRMED!
    assert done.action_confirmed is True
    assert done.decision == "ACTION_RECONCILED_CONFIRMED_REATTEMPT"
    assert mock_tms_app.state.store.mutation_write_count == 1


def test_failed_tms_exhaustion_never_sends_false_success_confirmation(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_http,
) -> None:
    mock_tms_http.post("/mock/v1/_admin/faults", json={"fail_next_n_500": 10})
    ndr = seeded_db.query(NDREvent).first()
    assert ndr is not None
    action_svc = TMSActionService(seeded_db, tms_client)
    engine = ConversationEngine(seeded_db, MockLLMProvider(), action_service=action_svc)

    start = engine.start_conversation(ndr_id=ndr.ndr_id)
    engine.process_customer_message(
        start.conversation_id,
        "tomorrow morning",
        reference_date=MONDAY_REF,
    )
    failed = engine.process_customer_message(
        start.conversation_id,
        "Yes, correct",
        reference_date=MONDAY_REF,
    )
    assert failed.action_confirmed is False
    assert failed.tms_action_state == TMSActionState.FAILED.value
    assert failed.agent_state == AgentState.ESCALATED.value
    for text in failed.outbound_messages:
        assert "FALSE_SUCCESS_CONFIRMATION" not in check_reply_policy(text, action_confirmed=False)


def test_address_update_rto_prepaid_and_customer_rejection_flows(
    seeded_db: Session,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    ndrs = seeded_db.query(NDREvent).limit(4).all()
    action_svc = TMSActionService(seeded_db, tms_client)
    engine = ConversationEngine(seeded_db, MockLLMProvider(), action_service=action_svc)

    # 1. Address update (with bad 5-digit pin rejected first)
    s1 = engine.start_conversation(ndr_id=ndrs[0].ndr_id)
    r_bad = engine.process_customer_message(
        s1.conversation_id,
        "Address galat hai. Flat 12, Demo Apt, Sector 5, SBI ATM ke paas, pincode 40002",
        reference_date=MONDAY_REF,
    )
    assert r_bad.decision == "REJECTED_INVALID_PINCODE"
    engine.process_customer_message(s1.conversation_id, "Sorry, 400021 hai", reference_date=MONDAY_REF)
    r_ok = engine.process_customer_message(s1.conversation_id, "Haan sahi hai", reference_date=MONDAY_REF)
    assert r_ok.action_confirmed is True
    assert seeded_db.get(Shipment, ndrs[0].shipment_id).current_status == ShipmentStatus.ADDRESS_UPDATED.value

    # 2. Prepaid link
    s2 = engine.start_conversation(ndr_id=ndrs[1].ndr_id)
    engine.process_customer_message(s2.conversation_id, "Send me a UPI link, I will pay now")
    p_ok = engine.process_customer_message(s2.conversation_id, "Yes, correct")
    assert p_ok.action_confirmed is True
    assert seeded_db.get(Shipment, ndrs[1].shipment_id).current_status == ShipmentStatus.PREPAID_LINK_SENT.value

    # 3. RTO confirmed
    s3 = engine.start_conversation(ndr_id=ndrs[2].ndr_id)
    engine.process_customer_message(s3.conversation_id, "I never ordered this. Cancel it.")
    rto_ok = engine.process_customer_message(s3.conversation_id, "Yes, correct")
    assert rto_ok.action_confirmed is True
    assert seeded_db.get(Shipment, ndrs[2].shipment_id).current_status == ShipmentStatus.RTO_MARKED.value

    # 4. Customer rejects confirmation -> NO mutation!
    s4 = engine.start_conversation(ndr_id=ndrs[3].ndr_id)
    engine.process_customer_message(s4.conversation_id, "tomorrow morning", reference_date=MONDAY_REF)
    rej = engine.process_customer_message(s4.conversation_id, "No", reference_date=MONDAY_REF)
    assert rej.decision == "CONFIRMATION_REJECTED"
    assert rej.action_confirmed is False
    assert seeded_db.query(TMSAction).filter_by(ndr_event_id=ndrs[3].id).count() == 0


def test_concurrent_reattempt_actions_produce_single_remote_write(
    tmp_path,
    tms_client: MockTMSClient,
    mock_tms_app,
) -> None:
    import os

    from sqlalchemy import create_engine, event

    from app.models import Base
    from app.services.ndr_ingestion_service import NDRIngestionService

    pg_url = os.getenv("TEST_DATABASE_URL")
    if pg_url:
        conc_engine = create_engine(pg_url, future=True)
        Base.metadata.drop_all(conc_engine)
    else:
        db_file = tmp_path / "concurrency.db"
        conc_engine = create_engine(
            f"sqlite:///{db_file}",
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )

        @event.listens_for(conc_engine, "connect")
        def _fk(conn, _rec) -> None:
            cur = conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    Base.metadata.create_all(conc_engine)
    factory = sessionmaker(bind=conc_engine, autoflush=False, expire_on_commit=False)
    try:
        with factory() as seed_sess:
            NDRIngestionService(seed_sess, tms_client).sync_all_pages(
                start_page=1, page_size=50, max_pages=1
            )
            ndr_id = seed_sess.query(NDREvent).first().ndr_id

        results: list[str] = []
        errors: list[Exception] = []
        barrier = threading.Barrier(2)

        def worker() -> None:
            with factory() as sess:
                svc = TMSActionService(sess, tms_client)
                barrier.wait()
                try:
                    act = svc.schedule_reattempt(
                        ndr_id=ndr_id,
                        delivery_date=MONDAY_REF + timedelta(days=1),
                        slot="morning",
                        reference_date=MONDAY_REF,
                    )
                    results.append(act.state)
                except Exception as exc:
                    errors.append(exc)

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Regardless of thread interleaving, remote TMS MUST receive exactly 1 committed write.
        assert mock_tms_app.state.store.mutation_write_count == 1
        assert TMSActionState.CONFIRMED.value in results
    finally:
        conc_engine.dispose()
