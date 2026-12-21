"""HTTPX client adapter targeting the local Mock TMS (/mock/v1/...).

Uses outbound token-bucket rate limiting, bounded exponential backoff on explicit
500/429 responses, mandatory Idempotency-Key headers on mutations, and strict
ambiguous-outcome detection for timeouts / lost responses (504 / dropped stream).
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
    TMSServerError,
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
from app.security.pii import default_pii_redactor

logger = logging.getLogger(__name__)


class MockTMSClient:
    """Reliable HTTPX client for the local Mock TMS service."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        timeout_seconds: float = 5.0,
        rate_limiter: TokenBucketRateLimiter | None = None,
        retry_policy: RetryPolicy | None = None,
        http_client: httpx.Client | None = None,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.rate_limiter = rate_limiter or TokenBucketRateLimiter(rate_per_minute=25)
        self.retry_policy = retry_policy or RetryPolicy()
        self._sleeper = sleeper
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout_seconds,
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"X-API-Key": self.api_key}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    def _parse_retry_after(self, response: httpx.Response) -> float | None:
        raw = response.headers.get("Retry-After")
        if raw is None:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    def _raise_for_status(self, response: httpx.Response, *, is_mutation: bool) -> None:
        code = response.status_code
        if 200 <= code < 300:
            return
        try:
            body = response.json()
        except Exception:
            body = {}
        detail = body.get("detail", body) if isinstance(body, dict) else {}
        error_code = detail.get("code") if isinstance(detail, dict) else None
        message = (
            detail.get("message")
            if isinstance(detail, dict) and isinstance(detail.get("message"), str)
            else f"TMS responded with HTTP {code}"
        )
        safe_message = default_pii_redactor.redact_text(message)

        if code == 429:
            raise TMSRateLimitError(safe_message, retry_after=self._parse_retry_after(response))
        if code == 504:
            raise TMSAmbiguousOutcomeError(safe_message, http_status=code)
        if code in (500, 502, 503):
            raise TMSServerError(safe_message, http_status=code)
        if code == 409:
            raise TMSConflictError(
                safe_message,
                details={"tms_code": error_code} if error_code else None,
            )
        raise TMSClientError(
            safe_message,
            http_status=code,
            retryable=False,
            ambiguous=False,
            code=error_code or "TMS_CLIENT_ERROR",
            details={"is_mutation": is_mutation},
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        operation_name: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        is_mutation: bool = False,
        allow_404: bool = False,
    ) -> tuple[httpx.Response, int]:
        def _send_once(_attempt: int) -> httpx.Response:
            self.rate_limiter.acquire(1.0)
            try:
                response = self._client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    headers=self._headers(idempotency_key=idempotency_key),
                )
            except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.RemoteProtocolError) as exc:
                if is_mutation:
                    raise TMSAmbiguousOutcomeError(
                        f"Network failure during mutation '{operation_name}': {type(exc).__name__}"
                    ) from exc
                raise TMSServerError(
                    f"Transient network failure during '{operation_name}': {type(exc).__name__}",
                    http_status=504,
                ) from exc
            except httpx.ConnectTimeout as exc:
                # Connection was never established, so safe to retry.
                raise TMSServerError(
                    f"Connect timeout during '{operation_name}': {type(exc).__name__}",
                    http_status=503,
                ) from exc
            except httpx.RequestError as exc:
                if is_mutation:
                    raise TMSAmbiguousOutcomeError(
                        f"Request error during mutation '{operation_name}': {type(exc).__name__}"
                    ) from exc
                raise TMSServerError(
                    f"Request error during '{operation_name}': {type(exc).__name__}",
                    http_status=503,
                ) from exc

            if allow_404 and response.status_code == 404:
                return response
            self._raise_for_status(response, is_mutation=is_mutation)
            return response

        return execute_with_retry(
            _send_once,
            policy=self.retry_policy,
            operation_name=operation_name,
            sleeper=self._sleeper,
        )

    def fetch_ndr_page(self, *, page: int = 1, page_size: int = 50) -> ExternalNDRPage:
        clamped_size = max(1, min(page_size, 50))
        response, _attempts = self._request(
            "GET",
            "/mock/v1/ndr-events",
            operation_name="fetch_ndr_page",
            params={"page": page, "page_size": clamped_size},
        )
        data = response.json()
        events = [
            ExternalNDREvent(
                ndr_id=item["ndr_id"],
                awb=item["awb"],
                brand=item["brand"],
                reason_code=item["reason_code"],
                courier_remark=item["courier_remark"],
                attempt_no=item["attempt_no"],
                attempted_at=item["attempted_at"],
                payment_mode=item["payment_mode"],
                cod_amount=item["cod_amount"],
                customer_name=item["customer"]["name"],
                customer_phone=item["customer"]["phone"],
                preferred_language=item["customer"].get("preferred_language"),
                address_line1=item["address"]["line1"],
                address_city=item["address"]["city"],
                address_pincode=item["address"]["pincode"],
                items=item.get("items", []),
                raw=item,
            )
            for item in data.get("items", [])
        ]
        return ExternalNDRPage(
            items=events,
            page=data["page"],
            page_size=data["page_size"],
            total=data["total"],
            has_more=data["has_more"],
        )

    def check_pincode(self, pincode: str) -> PincodeServiceabilityResult:
        response, _attempts = self._request(
            "GET",
            f"/mock/v1/pincodes/{pincode}",
            operation_name="check_pincode",
        )
        data = response.json()
        return PincodeServiceabilityResult(
            pincode=data["pincode"],
            serviceable=bool(data["serviceable"]),
            city=data.get("city"),
            reason=data.get("reason"),
        )

    def _mutate(
        self,
        *,
        path: str,
        operation_name: str,
        idempotency_key: str,
        body: dict[str, Any],
    ) -> ExternalActionResult:
        if not idempotency_key or not idempotency_key.strip():
            raise ValueError("idempotency_key is mandatory on all TMS mutations")
        response, attempts = self._request(
            "POST",
            path,
            operation_name=operation_name,
            json_body=body,
            idempotency_key=idempotency_key.strip(),
            is_mutation=True,
        )
        data = response.json()
        return ExternalActionResult(
            external_action_id=data["action_id"],
            ndr_id=data["ndr_id"],
            action_type=data["action_type"],
            idempotency_key=data["idempotency_key"],
            status=data["status"],
            http_status=response.status_code,
            attempts=attempts,
            replayed=bool(data.get("replayed", False)),
            response_body=default_pii_redactor.redact_payload(data),
        )

    def schedule_reattempt(
        self,
        *,
        ndr_id: str,
        delivery_date: date,
        slot: str,
        idempotency_key: str,
        notes: str | None = None,
    ) -> ExternalActionResult:
        payload: dict[str, Any] = {
            "delivery_date": delivery_date.isoformat(),
            "slot": slot,
        }
        if notes is not None:
            payload["notes"] = notes
        return self._mutate(
            path=f"/mock/v1/ndr-events/{ndr_id}/reattempt",
            operation_name="schedule_reattempt",
            idempotency_key=idempotency_key,
            body=payload,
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
    ) -> ExternalActionResult:
        payload: dict[str, Any] = {
            "line1": line1,
            "landmark": landmark,
            "pincode": pincode,
        }
        if city is not None:
            payload["city"] = city
        return self._mutate(
            path=f"/mock/v1/ndr-events/{ndr_id}/address-update",
            operation_name="update_address",
            idempotency_key=idempotency_key,
            body=payload,
        )

    def send_prepaid_link(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        send_sms: bool = True,
    ) -> ExternalActionResult:
        return self._mutate(
            path=f"/mock/v1/ndr-events/{ndr_id}/prepaid-link",
            operation_name="send_prepaid_link",
            idempotency_key=idempotency_key,
            body={"send_sms": send_sms},
        )

    def mark_rto(
        self,
        *,
        ndr_id: str,
        reason: str,
        idempotency_key: str,
    ) -> ExternalActionResult:
        return self._mutate(
            path=f"/mock/v1/ndr-events/{ndr_id}/rto",
            operation_name="mark_rto",
            idempotency_key=idempotency_key,
            body={"reason": reason},
        )

    def opt_out(
        self,
        *,
        ndr_id: str,
        idempotency_key: str,
        reason: str = "CUSTOMER_REQUESTED_STOP",
    ) -> ExternalActionResult:
        return self._mutate(
            path=f"/mock/v1/ndr-events/{ndr_id}/opt-out",
            operation_name="opt_out",
            idempotency_key=idempotency_key,
            body={"reason": reason},
        )

    def lookup_action_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> ExternalReconciliationResult:
        response, _attempts = self._request(
            "GET",
            f"/mock/v1/actions/by-idempotency-key/{idempotency_key}",
            operation_name="lookup_action_by_idempotency_key",
            allow_404=True,
        )
        if response.status_code == 404:
            return ExternalReconciliationResult(found=False)
        data = response.json()
        return ExternalReconciliationResult(
            found=True,
            external_action_id=data["action_id"],
            status=data["status"],
            response_body=default_pii_redactor.redact_payload(data),
        )
