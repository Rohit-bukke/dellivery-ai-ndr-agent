"""Abstract TMS client contract and neutral DTOs.

Isolates business services from the unverified real production TMS API contract.
When https://d1koyi9gmfyw6w.cloudfront.net/ docs are verified, implement a new
adapter conforming to TMSClient without changing domain services.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol


@dataclass(frozen=True)
class ExternalNDREvent:
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str
    attempt_no: int
    attempted_at: str
    payment_mode: str
    cod_amount: int
    customer_name: str
    customer_phone: str
    preferred_language: str | None
    address_line1: str
    address_city: str
    address_pincode: str
    items: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExternalNDRPage:
    items: list[ExternalNDREvent]
    page: int
    page_size: int
    total: int
    has_more: bool


@dataclass(frozen=True)
class PincodeServiceabilityResult:
    pincode: str
    serviceable: bool
    city: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class ExternalActionResult:
    external_action_id: str
    ndr_id: str
    action_type: str
    idempotency_key: str
    status: str
    http_status: int
    attempts: int = 1
    replayed: bool = False
    response_body: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExternalReconciliationResult:
    found: bool
    external_action_id: str | None = None
    status: str | None = None
    response_body: dict[str, Any] = field(default_factory=dict)


class TMSClient(Protocol):
    """Contract implemented by MockTMSClient and (later) LiveSandboxTMSClient."""

    def fetch_ndr_page(self, *, page: int = 1, page_size: int = 50) -> ExternalNDRPage:
        """Fetch one page of NDR events (up to 50 records/page)."""

    def check_pincode(self, pincode: str) -> PincodeServiceabilityResult:
        """Check whether a pincode is serviceable before mutating an address."""

    def schedule_reattempt(
        self,
        *,
        ndr_id: str,
        delivery_date: date,
        slot: str,
        idempotency_key: str,
        notes: str | None = None,
    ) -> ExternalActionResult:
        """Schedule a courier re-attempt with mandatory Idempotency-Key."""

    def update_address(
        self,
        *,
        ndr_id: str,
        line1: str,
        landmark: str,
        pincode: str,
        idempotency_key: str,
        city: str | None = None,
    ) -> ExternalActionResult:
        """Update shipment delivery address with mandatory Idempotency-Key."""

    def send_prepaid_link(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        send_sms: bool = True,
    ) -> ExternalActionResult:
        """Trigger COD-to-prepaid payment link with mandatory Idempotency-Key."""

    def mark_rto(
        self,
        *,
        ndr_id: str,
        reason: str,
        idempotency_key: str,
    ) -> ExternalActionResult:
        """Mark shipment for return-to-origin with mandatory Idempotency-Key."""

    def opt_out(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        reason: str = "CUSTOMER_REQUESTED_STOP",
    ) -> ExternalActionResult:
        """Record customer STOP / opt-out with mandatory Idempotency-Key."""

    def lookup_action_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ExternalReconciliationResult:
        """Read-only reconciliation query to check if an ambiguous write succeeded remotely."""
