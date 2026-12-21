"""MOCK-ONLY Pydantic schemas (NOT verified production TMS schemas)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class MockCustomer(BaseModel):
    name: str
    phone: str
    preferred_language: str | None = None


class MockAddress(BaseModel):
    line1: str
    city: str
    pincode: str


class MockItem(BaseModel):
    sku: str
    name: str
    qty: int


class MockNDREvent(BaseModel):
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str
    attempt_no: int
    attempted_at: str
    payment_mode: str
    cod_amount: int
    customer: MockCustomer
    address: MockAddress
    items: list[MockItem]


class MockNDRPageResponse(BaseModel):
    items: list[MockNDREvent]
    page: int
    page_size: int
    total: int
    total_pages: int
    has_more: bool


class MockPincodeResponse(BaseModel):
    pincode: str
    serviceable: bool
    city: str | None = None
    reason: str | None = None


class MockReattemptRequest(BaseModel):
    delivery_date: date
    slot: Literal["morning", "afternoon", "evening"]
    notes: str | None = None


class MockAddressUpdateRequest(BaseModel):
    line1: str = Field(min_length=3, max_length=300)
    landmark: str = Field(min_length=2, max_length=200)
    pincode: str = Field(min_length=1, max_length=12)
    city: str | None = None


class MockPrepaidLinkRequest(BaseModel):
    send_sms: bool = True


class MockRTORequest(BaseModel):
    reason: str = Field(min_length=2, max_length=200)


class MockOptOutRequest(BaseModel):
    reason: str = Field(default="CUSTOMER_REQUESTED_STOP", max_length=200)


class MockActionRecord(BaseModel):
    action_id: str
    ndr_id: str
    awb: str
    action_type: str
    idempotency_key: str
    payload_hash: str
    status: str = "CONFIRMED"
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    replayed: bool = False


class MockTenantCreateResponse(BaseModel):
    tenant_id: str
    api_key: str
    note: str = "MOCK ONLY — generated locally for development and testing"


class MockFaultConfigRequest(BaseModel):
    fail_next_n_500: int | None = Field(default=None, ge=0)
    drop_next_n_after_write: int | None = Field(default=None, ge=0)
    drop_mode: Literal["timeout_504", "sleep_and_504", "close_connection"] | None = None
    error_500_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    drop_response_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_ms: int | None = Field(default=None, ge=0)
    enforce_rate_limit: bool | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=1)
    unserviceable_pincodes: list[str] | None = None
