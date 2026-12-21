"""In-memory thread-safe state store and fault injector for the local Mock TMS."""

from __future__ import annotations

import hashlib
import json
import random
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mock_tms.config import MockTMSSettings
from mock_tms.schemas import MockActionRecord, MockNDREvent


def _synthetic_fallback_events(count: int = 120) -> list[dict[str, Any]]:
    """Deterministic synthetic records used when raw dataset file is unavailable (fresh clone / CI)."""
    brands = ("Demo Wear Co", "Demo Audio Labs", "Demo Skin Care", "Demo Home Living")
    reasons = (
        ("CUSTOMER_NOT_REACHABLE", "Phone switched off, no answer at door"),
        ("ADDRESS_ISSUE", "Incomplete flat number or landmark missing"),
        ("FUTURE_DELIVERY_REQUESTED", "Customer asked for delivery after 2 days"),
        ("CUSTOMER_REFUSED", "Customer declined at doorstep"),
        ("COD_NOT_READY", "Cash not available during attempt"),
    )
    languages = ("en", "hi", "hinglish", "ta")
    cities = (
        ("Mumbai", "400013"),
        ("Delhi", "110033"),
        ("Bengaluru", "560038"),
        ("Pune", "411001"),
        ("Chennai", "600020"),
        ("Hyderabad", "500001"),
    )
    records: list[dict[str, Any]] = []
    for i in range(1, count + 1):
        reason_code, remark = reasons[(i - 1) % len(reasons)]
        city, pincode = cities[(i - 1) % len(cities)]
        records.append(
            {
                "ndr_id": f"NDRMOCK{i:05d}",
                "awb": f"DLVMOCK{100000 + i}",
                "brand": brands[(i - 1) % len(brands)],
                "reason_code": reason_code,
                "courier_remark": remark,
                "attempt_no": ((i - 1) % 3) + 1,
                "attempted_at": f"2026-12-15T{(8 + (i % 10)):02d}:{(i % 60):02d}:00.000Z",
                "payment_mode": "COD",
                "cod_amount": 399 + (i * 15) % 1200,
                "customer": {
                    "name": f"Synthetic Buyer {i}",
                    "phone": f"90000{i:05d}",
                    "preferred_language": languages[(i - 1) % len(languages)],
                },
                "address": {
                    "line1": f"{i}, Synthetic Test Road, Block {(i % 9) + 1}",
                    "city": city,
                    "pincode": pincode,
                },
                "items": [{"sku": f"SYN{i:04d}", "name": "Demo Apparel Item", "qty": 1}],
            }
        )
    return records


def compute_mock_payload_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class MockTMSStore:
    """Thread-safe store holding seeded NDR events, idempotency records, and fault flags."""

    def __init__(self, settings: MockTMSSettings) -> None:
        self._lock = threading.Lock()
        self.settings = settings
        self.events: list[MockNDREvent] = []
        self.events_by_id: dict[str, MockNDREvent] = {}
        self.serviceable_pincode_cities: dict[str, str] = {}
        self.unserviceable_pincodes: set[str] = settings.unserviceable_pincode_set()
        self.valid_api_keys: set[str] = {settings.mock_tms_api_key}
        self.actions_by_idem_key: dict[tuple[str, str], MockActionRecord] = {}
        self.actions_by_plain_idem_key: dict[str, MockActionRecord] = {}
        self.actions_by_ndr_id: dict[str, list[MockActionRecord]] = {}
        self.active_reattempts: dict[str, str] = {}  # ndr_id -> action_id
        self.opted_out_awbs: set[str] = set()

        # Fault injection state
        self.fail_next_n_500: int = 0
        self.drop_next_n_after_write: int = 0
        self.drop_mode: str = "timeout_504"
        self.error_500_rate: float = settings.mock_tms_error_500_rate
        self.drop_response_rate: float = settings.mock_tms_drop_response_rate
        self.latency_ms: int = settings.mock_tms_latency_ms
        self.enforce_rate_limit: bool = settings.mock_tms_enforce_rate_limit

        # Observability counters (handy for tests)
        self.total_requests: int = 0
        self.mutation_write_count: int = 0
        self.replayed_write_count: int = 0
        self.injected_500_count: int = 0
        self.dropped_response_count: int = 0

        self._load_events()

    def _load_events(self) -> None:
        path = Path(self.settings.mock_tms_dataset_path)
        raw_items: list[dict[str, Any]] = []
        if path.exists():
            with path.open("r", encoding="utf-8") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    raw_items.append(json.loads(stripped))
                    if len(raw_items) >= self.settings.mock_tms_max_records:
                        break
        else:
            raw_items = _synthetic_fallback_events()

        self.events = [MockNDREvent.model_validate(item) for item in raw_items]
        self.events_by_id = {evt.ndr_id: evt for evt in self.events}
        for evt in self.events:
            pin = evt.address.pincode
            if pin not in self.unserviceable_pincodes:
                self.serviceable_pincode_cities[pin] = evt.address.city

    def reset(self, *, keep_events: bool = True) -> None:
        with self._lock:
            self.actions_by_idem_key.clear()
            self.actions_by_plain_idem_key.clear()
            self.actions_by_ndr_id.clear()
            self.active_reattempts.clear()
            self.opted_out_awbs.clear()
            self.fail_next_n_500 = 0
            self.drop_next_n_after_write = 0
            self.drop_mode = "timeout_504"
            self.error_500_rate = self.settings.mock_tms_error_500_rate
            self.drop_response_rate = self.settings.mock_tms_drop_response_rate
            self.latency_ms = self.settings.mock_tms_latency_ms
            self.enforce_rate_limit = self.settings.mock_tms_enforce_rate_limit
            self.unserviceable_pincodes = self.settings.unserviceable_pincode_set()
            self.total_requests = 0
            self.mutation_write_count = 0
            self.replayed_write_count = 0
            self.injected_500_count = 0
            self.dropped_response_count = 0
            if not keep_events:
                self._load_events()

    def should_inject_500(self) -> bool:
        with self._lock:
            if self.fail_next_n_500 > 0:
                self.fail_next_n_500 -= 1
                self.injected_500_count += 1
                return True
            if self.error_500_rate > 0 and random.random() < self.error_500_rate:
                self.injected_500_count += 1
                return True
            return False

    def should_drop_response_after_write(self) -> str | None:
        with self._lock:
            if self.drop_next_n_after_write > 0:
                self.drop_next_n_after_write -= 1
                self.dropped_response_count += 1
                return self.drop_mode
            if self.drop_response_rate > 0 and random.random() < self.drop_response_rate:
                self.dropped_response_count += 1
                return self.drop_mode
            return None

    def register_action(
        self,
        *,
        api_key: str,
        idempotency_key: str,
        ndr_id: str,
        action_type: str,
        payload: dict[str, Any],
    ) -> tuple[MockActionRecord | None, str | None]:
        """Atomically persist or deduplicate a mutation.

        Returns (record, conflict_reason). If conflict_reason is set, reject with HTTP 409.
        """
        payload_hash = compute_mock_payload_hash(
            {"ndr_id": ndr_id, "action_type": action_type, "payload": payload}
        )
        with self._lock:
            event = self.events_by_id.get(ndr_id)
            if event is None:
                return None, "NOT_FOUND"

            scoped_key = (api_key, idempotency_key)
            existing = self.actions_by_idem_key.get(scoped_key)
            if existing is not None:
                if existing.payload_hash != payload_hash:
                    return None, "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_PAYLOAD"
                self.replayed_write_count += 1
                return existing.model_copy(update={"replayed": True}), None

            # Prevent double-booking a second distinct re-attempt on the same NDR event.
            if action_type == "REATTEMPT" and ndr_id in self.active_reattempts:
                return None, "DUPLICATE_REATTEMPT_NOT_ALLOWED"

            record = MockActionRecord(
                action_id=f"mockact_{uuid.uuid4().hex[:16]}",
                ndr_id=ndr_id,
                awb=event.awb,
                action_type=action_type,
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                status="CONFIRMED",
                details=payload,
                created_at=datetime.now(UTC),
                replayed=False,
            )
            self.actions_by_idem_key[scoped_key] = record
            self.actions_by_plain_idem_key[idempotency_key] = record
            self.actions_by_ndr_id.setdefault(ndr_id, []).append(record)
            self.mutation_write_count += 1

            if action_type == "REATTEMPT":
                self.active_reattempts[ndr_id] = record.action_id
            elif action_type == "OPT_OUT":
                self.opted_out_awbs.add(event.awb)

            return record, None
