"""Held-out paraphrase evaluator measuring accuracy and INR cost per rescued shipment."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.integrations.llm.contracts import LLMProvider
from app.integrations.llm.mock_provider import MockLLMProvider
from app.models import Base, BrandConfiguration, NDREvent, Shipment
from app.services.conversation_engine import ConversationEngine


@dataclass
class ParaphraseReport:
    total: int
    passed: int
    failed: list[dict[str, Any]] = field(default_factory=list)
    rescued_count: int = 0
    total_cost_inr: Decimal = Decimal("0.0000")
    provider_name: str = "mock"

    @property
    def accuracy(self) -> float:
        return (self.passed / self.total) if self.total else 0.0

    @property
    def cost_per_rescued_inr(self) -> Decimal | None:
        if self.rescued_count == 0:
            return None
        return (self.total_cost_inr / Decimal(self.rescued_count)).quantize(Decimal("0.0001"))


def run_paraphrase_evaluation(
    path: str | Path | None = None,
    *,
    llm_provider: LLMProvider | None = None,
    reference_date: date = date(2026, 12, 21),
) -> ParaphraseReport:
    """Replay held-out paraphrases in an isolated in-memory DB and report honest scores."""
    target = Path(path) if path is not None else Path(__file__).with_name("paraphrases.json")
    items = json.loads(target.read_text(encoding="utf-8"))
    provider = llm_provider or MockLLMProvider()
    engine_db = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine_db)
    factory = sessionmaker(bind=engine_db, autoflush=False, expire_on_commit=False)

    report = ParaphraseReport(total=len(items), passed=0, provider_name=provider.provider_name)
    try:
        with factory() as session:
            brand = BrandConfiguration(brand_name="Eval Paraphrase Brand", slug="eval-para-brand")
            session.add(brand)
            session.flush()
            for item in items:
                ship = Shipment(
                    awb=f"PARA_{item['id']}",
                    brand_id=brand.id,
                    customer_name="Synthetic Eval User",
                    customer_phone="9000099999",
                    customer_phone_hash=f"phash_{item['id']}",
                    preferred_language=item["lang"],
                    payment_mode="COD",
                    cod_amount=599,
                    address_line1="100 Eval Lane",
                    address_landmark="Eval Chowk",
                    address_city="Pune",
                    address_pincode="411001",
                )
                session.add(ship)
                session.flush()
                ndr = NDREvent(
                    ndr_id=f"NDR_PARA_{item['id']}",
                    shipment_id=ship.id,
                    reason_code=item["reason"],
                    courier_remark="Synthetic paraphrase eval",
                    attempt_no=1,
                    attempted_at=datetime.now(UTC),
                )
                session.add(ndr)
                session.commit()

                conv_engine = ConversationEngine(session, provider)
                start = conv_engine.start_conversation(ndr_id=ndr.ndr_id)
                last_turn = start
                for msg in item["turns"]:
                    last_turn = conv_engine.process_customer_message(
                        start.conversation_id,
                        msg,
                        reference_date=reference_date,
                    )
                    report.total_cost_inr += last_turn.cost_inr

                from app.models import Conversation

                conv = session.get(Conversation, start.conversation_id)
                actual_outcome = conv.resolved_outcome if conv else None
                actual_state = last_turn.agent_state
                ok = (
                    actual_state == item["expected_state"]
                    and actual_outcome == item["expected_outcome"]
                )
                if ok:
                    report.passed += 1
                    if actual_outcome in ("reattempt", "address_update", "prepaid_link"):
                        report.rescued_count += 1
                else:
                    report.failed.append(
                        {
                            "id": item["id"],
                            "lang": item["lang"],
                            "expected_state": item["expected_state"],
                            "actual_state": actual_state,
                            "expected_outcome": item["expected_outcome"],
                            "actual_outcome": actual_outcome,
                        }
                    )
    finally:
        engine_db.dispose()
    return report
