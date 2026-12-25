"""Production adapter for the live Dellivery TMS sandbox (https://d2fx6o52qv8n2b.cloudfront.net).

Contract verified against the live sandbox on 2026-12-25 (see docs/tms-sandbox.md).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx

from app.core.exceptions import (
    TMSAmbiguousOutcomeError,
    TMSClientError,
    TMSConflictError,
    TMSRateLimitError,
)
from app.integrations.tms.contracts import (
    ExternalActionResult,
    ExternalNDREvent,
    ExternalNDRPage,
    ExternalReconciliationResult,
    PincodeServiceabilityResult,
)
from app.integrations.tms.rate_limiter import TokenBucketRateLimiter
from app.integrations.tms.retry import RetryPolicy, execute_with_retry

logger = logging.getLogger(__name__)

LIVE_SANDBOX_DEFAULT_URL = "https://d2fx6o52qv8n2b.cloudfront.net"


def _parse_ndr_item(item: dict[str, Any]) -> ExternalNDREvent:
    customer = item.get("customer") or {}
    address = item.get("address") or {}
    return ExternalNDREvent(
        ndr_id=str(item["ndr_id"]),
        awb=str(item["awb"]),
        brand=str(item.get("brand") or "Unknown"),
        reason_code=str(item.get("reason_code") or "CUSTOMER_NOT_REACHABLE"),
        courier_remark=str(item.get("courier_remark") or ""),
        attempt_no=int(item.get("attempt_no") or 1),
        attempted_at=str(item.get("attempted_at") or ""),
        payment_mode=str(item.get("payment_mode") or "COD"),
        cod_amount=int(item.get("cod_amount") or 0),
        customer_name=str(customer.get("name") or ""),
        customer_phone=str(customer.get("phone") or ""),
        preferred_language=customer.get("preferred_language"),
        address_line1=str(address.get("line1") or ""),
        address_city=str(address.get("city") or ""),
        address_pincode=str(address.get("pincode") or ""),
        items=list(item.get("items") or []),
        raw=item,
    )


def _extract_error(resp: httpx.Response) -> tuple[str, str]:
    try:
        payload = resp.json()
        err = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(err, dict):
            return str(err.get("code") or "TMS_ERROR"), str(err.get("message") or resp.text)
    except ValueError:
        pass
    return "TMS_ERROR", resp.text[:300] or f"HTTP {resp.status_code}"


class LiveTMSClient:
    """Resilient Bearer-authenticated client for the live Dellivery TMS sandbox."""

    def __init__(
        self,
        *,
        base_url: str = LIVE_SANDBOX_DEFAULT_URL,
        api_key: str,
        timeout_seconds: float = 10.0,
        rate_limiter: TokenBucketRateLimiter | None = None,
        retry_policy: RetryPolicy | None = None,
        http_client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("LiveTMSClient requires a non-empty Bearer API key")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.rate_limiter = rate_limiter or TokenBucketRateLimiter(rate_per_minute=25)
        self.retry_policy = retry_policy or RetryPolicy(
            max_retries=3,
            base_delay_seconds=0.5,
            max_delay_seconds=8.0,
            jitter_ratio=0.25,
        )
        self._sleeper = sleeper
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
        )
        # In-process ndr_id -> awb lookup populated from reads or registered by TMSActionService.
        self._ndr_to_awb: dict[str, str] = {}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def register_ndr_awb(self, ndr_id: str, awb: str) -> None:
        """Record mapping so write calls can address /v1/shipments/{awb}/... directly."""
        if ndr_id and awb:
            self._ndr_to_awb[ndr_id] = awb

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _request_with_resilience(
        self,
        method: str,
        path: str,
        *,
        operation_name: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        is_mutation: bool = False,
    ) -> tuple[httpx.Response, int]:
        def _once(_attempt: int) -> httpx.Response:
            self.rate_limiter.acquire(1.0)
            try:
                resp = self._client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=self._headers(idempotency_key=idempotency_key),
                )
            except (httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError) as exc:
                if is_mutation:
                    raise TMSAmbiguousOutcomeError(
                        f"Lost response after sending {operation_name}: {type(exc).__name__}"
                    ) from exc
                raise TMSClientError(
                    f"Transient read error on {operation_name}: {type(exc).__name__}",
                    retryable=True,
                ) from exc
            except httpx.ConnectError as exc:
                raise TMSClientError(
                    f"TMS connection error on {operation_name}: {type(exc).__name__}",
                    retryable=True,
                ) from exc

            if resp.status_code == 429:
                ra_raw = resp.headers.get("Retry-After")
                retry_after = float(ra_raw) if ra_raw and ra_raw.replace(".", "", 1).isdigit() else None
                raise TMSRateLimitError(
                    "TMS sandbox rate limit exceeded (429).",
                    retry_after=retry_after,
                )
            if resp.status_code in (502, 504) and is_mutation:
                raise TMSAmbiguousOutcomeError(
                    f"Ambiguous gateway response ({resp.status_code}) on {operation_name}",
                    http_status=resp.status_code,
                )
            if resp.status_code >= 500:
                code, msg = _extract_error(resp)
                raise TMSClientError(
                    f"TMS server error ({resp.status_code}): {msg}",
                    code=code,
                    http_status=resp.status_code,
                    retryable=True,
                )
            if resp.status_code == 409:
                code, msg = _extract_error(resp)
                raise TMSConflictError(msg, code=code, http_status=409)
            if resp.status_code >= 400:
                code, msg = _extract_error(resp)
                raise TMSClientError(
                    msg,
                    code=code,
                    http_status=resp.status_code,
                    retryable=False,
                )
            return resp

        return execute_with_retry(
            _once,
            policy=self.retry_policy,
            operation_name=operation_name,
            sleeper=self._sleeper,
        )

    def fetch_ndr_page(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        status_filter: str = "open",
    ) -> ExternalNDRPage:
        per_page = max(1, min(page_size, 50))
        resp, _attempts = self._request_with_resilience(
            "GET",
            "/v1/ndr",
            operation_name="fetch_ndr_page",
            params={"status": status_filter, "page": page, "per_page": per_page},
        )
        body = resp.json()
        raw_items = list(body.get("data") or [])
        items = [_parse_ndr_item(x) for x in raw_items]
        for evt in items:
            self._ndr_to_awb[evt.ndr_id] = evt.awb
        return ExternalNDRPage(
            items=items,
            page=int(body.get("page") or page),
            page_size=int(body.get("per_page") or per_page),
            total=int(body.get("total") or len(items)),
            has_more=body.get("next_page") is not None,
        )

    def fetch_ndr_by_awb(self, awb: str) -> ExternalNDREvent | None:
        """Direct 1-request AWB lookup supported by the live sandbox (avoids 40-page scans)."""
        resp, _attempts = self._request_with_resilience(
            "GET",
            "/v1/ndr",
            operation_name="fetch_ndr_by_awb",
            params={"awb": awb},
        )
        body = resp.json()
        items = list(body.get("data") or [])
        if not items:
            return None
        evt = _parse_ndr_item(items[0])
        self._ndr_to_awb[evt.ndr_id] = evt.awb
        return evt

    def fetch_shipment(self, awb: str) -> dict[str, Any]:
        resp, _attempts = self._request_with_resilience(
            "GET",
            f"/v1/shipments/{awb}",
            operation_name="fetch_shipment",
        )
        return dict(resp.json())

    def check_pincode(self, pincode: str) -> PincodeServiceabilityResult:
        resp, _attempts = self._request_with_resilience(
            "GET",
            f"/v1/pincodes/{pincode}",
            operation_name="check_pincode",
        )
        body = resp.json()
        is_valid = bool(body.get("valid"))
        serviceable = bool(body.get("serviceable"))
        reason = None if serviceable else ("INVALID_FORMAT" if not is_valid else "NOT_SERVICEABLE")
        return PincodeServiceabilityResult(
            pincode=str(body.get("pincode") or pincode),
            serviceable=serviceable,
            city=None,
            reason=reason,
        )

    def register_webhook(self, url: str) -> dict[str, Any]:
        resp, _attempts = self._request_with_resilience(
            "POST",
            "/v1/webhooks",
            operation_name="register_webhook",
            json_body={"url": url},
            is_mutation=False,
        )
        return dict(resp.json())

    def create_sandbox_ndr(
        self,
        *,
        reason_code: str = "CUSTOMER_NOT_REACHABLE",
        language: str = "en",
        customer_name: str = "Sandbox Test User",
    ) -> ExternalNDREvent:
        resp, _attempts = self._request_with_resilience(
            "POST",
            "/v1/sandbox/ndr",
            operation_name="create_sandbox_ndr",
            json_body={
                "reason_code": reason_code,
                "language": language,
                "customer_name": customer_name,
            },
            is_mutation=False,
        )
        evt = _parse_ndr_item(resp.json())
        self._ndr_to_awb[evt.ndr_id] = evt.awb
        return evt

    def _resolve_awb(self, ndr_id: str, awb: str | None = None) -> str:
        if awb:
            self._ndr_to_awb[ndr_id] = awb
            return awb
        known = self._ndr_to_awb.get(ndr_id)
        if known:
            return known
        raise TMSClientError(
            f"Cannot map ndr_id '{ndr_id}' to an AWB for live TMS write.",
            code="AWB_MAPPING_MISSING",
            retryable=False,
        )

    def _mutate(
        self,
        *,
        ndr_id: str,
        awb: str,
        action_type: str,
        path: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> ExternalActionResult:
        resp, attempts = self._request_with_resilience(
            "POST",
            path,
            operation_name=f"live_{action_type.lower()}",
            json_body=payload,
            idempotency_key=idempotency_key,
            is_mutation=True,
        )
        body = dict(resp.json())
        return ExternalActionResult(
            external_action_id=f"live:{awb}:{action_type.lower()}",
            ndr_id=ndr_id,
            action_type=action_type,
            idempotency_key=idempotency_key,
            status="CONFIRMED",
            http_status=resp.status_code,
            attempts=attempts,
            replayed=bool(resp.headers.get("Idempotency-Replayed", "").lower() == "true"),
            response_body=body,
        )

    def schedule_reattempt(
        self,
        *,
        ndr_id: str,
        delivery_date: date,
        slot: str,
        idempotency_key: str,
        notes: str | None = None,
        awb: str | None = None,
    ) -> ExternalActionResult:
        resolved_awb = self._resolve_awb(ndr_id, awb)
        return self._mutate(
            ndr_id=ndr_id,
            awb=resolved_awb,
            action_type="REATTEMPT",
            path=f"/v1/shipments/{resolved_awb}/reattempt",
            payload={
                "date": delivery_date.isoformat(),
                "slot": slot,
                "note": notes or "Scheduled via Dellivery AI NDR Agent",
            },
            idempotency_key=idempotency_key,
        )

    def update_address(
        self,
        *,
        ndr_id: str,
        line1: str,
        landmark: str,
        pincode: str,
        idempotency_key: str,
        city: str | None = None,
        awb: str | None = None,
    ) -> ExternalActionResult:
        resolved_awb = self._resolve_awb(ndr_id, awb)
        return self._mutate(
            ndr_id=ndr_id,
            awb=resolved_awb,
            action_type="ADDRESS_UPDATE",
            path=f"/v1/shipments/{resolved_awb}/address",
            payload={
                "line1": line1,
                "landmark": landmark,
                "city": city or "",
                "pincode": pincode,
            },
            idempotency_key=idempotency_key,
        )

    def send_prepaid_link(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        send_sms: bool = True,
        awb: str | None = None,
    ) -> ExternalActionResult:
        del send_sms  # Live sandbox contract takes {"mode": "prepaid"} only.
        resolved_awb = self._resolve_awb(ndr_id, awb)
        return self._mutate(
            ndr_id=ndr_id,
            awb=resolved_awb,
            action_type="PREPAID_LINK",
            path=f"/v1/shipments/{resolved_awb}/payment-mode",
            payload={"mode": "prepaid"},
            idempotency_key=idempotency_key,
        )

    def mark_rto(
        self,
        *,
        ndr_id: str,
        reason: str,
        idempotency_key: str,
        awb: str | None = None,
    ) -> ExternalActionResult:
        resolved_awb = self._resolve_awb(ndr_id, awb)
        return self._mutate(
            ndr_id=ndr_id,
            awb=resolved_awb,
            action_type="MARK_RTO",
            path=f"/v1/shipments/{resolved_awb}/rto",
            payload={"reason": reason},
            idempotency_key=idempotency_key,
        )

    def opt_out(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        reason: str = "CUSTOMER_REQUESTED_STOP",
        awb: str | None = None,
    ) -> ExternalActionResult:
        del reason  # Live sandbox contract takes {}.
        resolved_awb = self._resolve_awb(ndr_id, awb)
        return self._mutate(
            ndr_id=ndr_id,
            awb=resolved_awb,
            action_type="OPT_OUT",
            path=f"/v1/shipments/{resolved_awb}/opt-out",
            payload={},
            idempotency_key=idempotency_key,
        )

    def lookup_action_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ExternalReconciliationResult:
        """Real sandbox does not expose key-lookup; callers must use reconcile_action_from_shipment."""
        del idempotency_key
        return ExternalReconciliationResult(found=False)

    def reconcile_action_from_shipment(
        self,
        *,
        awb: str,
        action_type: str,
        payload: dict[str, Any],
    ) -> ExternalReconciliationResult:
        """Read-only reconciliation via GET /v1/shipments/{awb} before retrying an ambiguous write."""
        snapshot = self.fetch_shipment(awb)
        status_val = str(snapshot.get("status") or "")
        timeline = list(snapshot.get("timeline") or [])
        events = {str(e.get("event") or "") for e in timeline}

        matched = False
        if action_type == "REATTEMPT":
            nxt = snapshot.get("next_attempt") or {}
            expected_date = str(payload.get("delivery_date") or payload.get("date") or "")
            expected_slot = str(payload.get("slot") or "")
            matched = (
                status_val == "REATTEMPT_SCHEDULED"
                and (not expected_date or str(nxt.get("date") or "") == expected_date)
                and (not expected_slot or str(nxt.get("slot") or "") == expected_slot)
            )
        elif action_type == "ADDRESS_UPDATE":
            addr = snapshot.get("address") or {}
            expected_pin = str(payload.get("pincode") or "")
            matched = "ADDRESS_UPDATED" in events and (
                not expected_pin or str(addr.get("pincode") or "") == expected_pin
            )
        elif action_type == "PREPAID_LINK":
            matched = (
                snapshot.get("payment_mode") == "PREPAID_PENDING"
                or "PAYMENT_LINK_SENT" in events
                or bool(snapshot.get("payment_link"))
            )
        elif action_type == "MARK_RTO":
            matched = status_val == "RTO_CONFIRMED" or "RTO_CONFIRMED" in events
        elif action_type == "OPT_OUT":
            matched = bool(snapshot.get("opted_out")) or "CUSTOMER_OPTED_OUT" in events

        if matched:
            return ExternalReconciliationResult(
                found=True,
                external_action_id=f"live:{awb}:{action_type.lower()}",
                status="CONFIRMED",
                response_body=snapshot,
            )
        return ExternalReconciliationResult(found=False, response_body=snapshot)
