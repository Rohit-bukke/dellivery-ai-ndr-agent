"""Standalone FastAPI application for the local Mock TMS.

All endpoints live under /mock/v1/... to make explicit that these routes simulate
confirmed behavioral constraints only — NOT the unverified production TMS contract.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse

from mock_tms.config import MockTMSSettings
from mock_tms.rate_limiter import SlidingWindowRateLimiter
from mock_tms.schemas import (
    MockActionRecord,
    MockAddressUpdateRequest,
    MockFaultConfigRequest,
    MockNDRPageResponse,
    MockOptOutRequest,
    MockPincodeResponse,
    MockPrepaidLinkRequest,
    MockReattemptRequest,
    MockRTORequest,
    MockTenantCreateResponse,
)
from mock_tms.store import MockTMSStore

_PINCODE_RE = re.compile(r"^\d{6}$")


def create_mock_tms_app(settings: MockTMSSettings | None = None) -> FastAPI:
    cfg = settings or MockTMSSettings()
    store = MockTMSStore(cfg)
    limiter = SlidingWindowRateLimiter(limit_per_minute=cfg.mock_tms_rate_limit_per_minute)

    app = FastAPI(
        title="Dellivery Local Mock TMS",
        version="0.2.0",
        description=(
            "MOCK ONLY — simulates confirmed operational constraints from the challenge pack "
            "(50/page pagination, 30 req/min rate limit, HTTP 500s, pincode check, "
            "Idempotency-Key deduplication, and lost response after write)."
        ),
    )
    app.state.store = store
    app.state.limiter = limiter

    async def apply_latency() -> None:
        if store.latency_ms > 0:
            await asyncio.sleep(store.latency_ms / 1000.0)

    def require_auth_and_rate_limit(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ) -> str:
        if not x_api_key or x_api_key not in store.valid_api_keys:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={"code": "UNAUTHORIZED", "message": "Missing or invalid X-API-Key header."},
            )
        store.total_requests += 1
        if store.enforce_rate_limit:
            allowed, retry_after = limiter.check_and_consume(x_api_key)
            if not allowed:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail={
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": f"Limit of {limiter.limit_per_minute} requests/minute exceeded.",
                    },
                    headers={"Retry-After": str(retry_after)},
                )
        return x_api_key

    def require_idempotency_key(
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> str:
        if not idempotency_key or not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "code": "MISSING_IDEMPOTENCY_KEY",
                    "message": "Idempotency-Key header is required on all mutation endpoints.",
                },
            )
        return idempotency_key.strip()

    async def maybe_inject_500() -> None:
        await apply_latency()
        if store.should_inject_500():
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={
                    "code": "MOCK_TMS_INTERNAL_ERROR",
                    "message": "Simulated transient TMS HTTP 500 error.",
                },
            )

    def handle_post_write_fault(record: MockActionRecord) -> Any:
        drop_mode = store.should_drop_response_after_write()
        if drop_mode is None:
            return record
        # Mutation ALREADY succeeded and is persisted in store!
        return JSONResponse(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            content={
                "code": "MOCK_LOST_RESPONSE_AFTER_WRITE",
                "message": (
                    f"Simulated {drop_mode}: response lost after server committed mutation. "
                    "Reconcile before retrying."
                ),
            },
        )

    def execute_mutation(
        *,
        api_key: str,
        idempotency_key: str,
        ndr_id: str,
        action_type: str,
        payload: dict[str, Any],
    ) -> Any:
        record, err = store.register_action(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type=action_type,
            payload=payload,
        )
        if err == "NOT_FOUND":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "NDR_NOT_FOUND", "message": f"NDR event '{ndr_id}' not found."},
            )
        if err == "IDEMPOTENCY_KEY_REUSED_WITH_DIFFERENT_PAYLOAD":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": err,
                    "message": "Idempotency-Key was already used with a different request payload.",
                },
            )
        if err == "DUPLICATE_REATTEMPT_NOT_ALLOWED":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": err,
                    "message": f"Re-attempt already booked for '{ndr_id}'. Double-booking blocked.",
                },
            )
        assert record is not None
        return handle_post_write_fault(record)

    @app.get("/mock/v1/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "mock_tms",
            "contract": "MOCK_ONLY_NOT_PRODUCTION",
            "seeded_events": len(store.events),
            "mutation_write_count": store.mutation_write_count,
        }

    @app.post("/mock/v1/auth/tenants", response_model=MockTenantCreateResponse)
    async def create_mock_tenant() -> MockTenantCreateResponse:
        api_key = f"mockkey_{uuid.uuid4().hex}"
        store.valid_api_keys.add(api_key)
        return MockTenantCreateResponse(tenant_id=f"tenant_{uuid.uuid4().hex[:8]}", api_key=api_key)

    @app.get("/mock/v1/ndr-events", response_model=MockNDRPageResponse)
    async def list_ndr_events(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=50),
        _api_key: str = Depends(require_auth_and_rate_limit),
    ) -> MockNDRPageResponse:
        await maybe_inject_500()
        total = len(store.events)
        total_pages = (total + page_size - 1) // page_size if total else 0
        start = (page - 1) * page_size
        end = start + page_size
        page_items = store.events[start:end]
        return MockNDRPageResponse(
            items=page_items,
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
            has_more=end < total,
        )

    @app.get("/mock/v1/pincodes/{pincode}", response_model=MockPincodeResponse)
    async def check_pincode(
        pincode: str,
        _api_key: str = Depends(require_auth_and_rate_limit),
    ) -> MockPincodeResponse:
        await maybe_inject_500()
        if not _PINCODE_RE.fullmatch(pincode):
            return MockPincodeResponse(
                pincode=pincode,
                serviceable=False,
                reason="INVALID_PINCODE_FORMAT",
            )
        if pincode in store.unserviceable_pincodes:
            return MockPincodeResponse(
                pincode=pincode,
                serviceable=False,
                reason="UNSERVICEABLE_AREA",
            )
        city = store.serviceable_pincode_cities.get(pincode)
        if city is not None or pincode[0] in "12345678":
            return MockPincodeResponse(pincode=pincode, serviceable=True, city=city)
        return MockPincodeResponse(
            pincode=pincode,
            serviceable=False,
            reason="UNSERVICEABLE_AREA",
        )

    @app.post("/mock/v1/ndr-events/{ndr_id}/reattempt", response_model=MockActionRecord)
    async def schedule_reattempt(
        ndr_id: str,
        body: MockReattemptRequest,
        api_key: str = Depends(require_auth_and_rate_limit),
        idempotency_key: str = Depends(require_idempotency_key),
    ) -> Any:
        await maybe_inject_500()
        if body.delivery_date.weekday() == 6:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "SUNDAY_NOT_ALLOWED", "message": "Re-attempt rejected on Sunday."},
            )
        return execute_mutation(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type="REATTEMPT",
            payload=body.model_dump(mode="json"),
        )

    @app.post("/mock/v1/ndr-events/{ndr_id}/address-update", response_model=MockActionRecord)
    async def update_address(
        ndr_id: str,
        body: MockAddressUpdateRequest,
        api_key: str = Depends(require_auth_and_rate_limit),
        idempotency_key: str = Depends(require_idempotency_key),
    ) -> Any:
        await maybe_inject_500()
        if not _PINCODE_RE.fullmatch(body.pincode) or body.pincode in store.unserviceable_pincodes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": "PINCODE_UNSERVICEABLE",
                    "message": f"Pincode '{body.pincode}' is invalid or unserviceable.",
                },
            )
        return execute_mutation(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type="ADDRESS_UPDATE",
            payload=body.model_dump(mode="json"),
        )

    @app.post("/mock/v1/ndr-events/{ndr_id}/prepaid-link", response_model=MockActionRecord)
    async def send_prepaid_link(
        ndr_id: str,
        body: MockPrepaidLinkRequest,
        api_key: str = Depends(require_auth_and_rate_limit),
        idempotency_key: str = Depends(require_idempotency_key),
    ) -> Any:
        await maybe_inject_500()
        return execute_mutation(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type="PREPAID_LINK",
            payload=body.model_dump(mode="json"),
        )

    @app.post("/mock/v1/ndr-events/{ndr_id}/rto", response_model=MockActionRecord)
    async def mark_rto(
        ndr_id: str,
        body: MockRTORequest,
        api_key: str = Depends(require_auth_and_rate_limit),
        idempotency_key: str = Depends(require_idempotency_key),
    ) -> Any:
        await maybe_inject_500()
        return execute_mutation(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type="MARK_RTO",
            payload=body.model_dump(mode="json"),
        )

    @app.post("/mock/v1/ndr-events/{ndr_id}/opt-out", response_model=MockActionRecord)
    async def opt_out(
        ndr_id: str,
        body: MockOptOutRequest,
        api_key: str = Depends(require_auth_and_rate_limit),
        idempotency_key: str = Depends(require_idempotency_key),
    ) -> Any:
        await maybe_inject_500()
        return execute_mutation(
            api_key=api_key,
            idempotency_key=idempotency_key,
            ndr_id=ndr_id,
            action_type="OPT_OUT",
            payload=body.model_dump(mode="json"),
        )

    @app.get(
        "/mock/v1/actions/by-idempotency-key/{idempotency_key}",
        response_model=MockActionRecord,
    )
    async def lookup_action_by_idempotency_key(
        idempotency_key: str,
        api_key: str = Depends(require_auth_and_rate_limit),
    ) -> MockActionRecord:
        await maybe_inject_500()
        record = store.actions_by_idem_key.get((api_key, idempotency_key))
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "ACTION_NOT_FOUND", "message": "No action found for key."},
            )
        return record

    @app.get("/mock/v1/ndr-events/{ndr_id}/actions", response_model=list[MockActionRecord])
    async def list_actions_for_ndr(
        ndr_id: str,
        _api_key: str = Depends(require_auth_and_rate_limit),
    ) -> list[MockActionRecord]:
        await maybe_inject_500()
        return list(store.actions_by_ndr_id.get(ndr_id, []))

    # --- Mock-only admin fault-injection controls (NOT rate-limited) ---

    @app.post("/mock/v1/_admin/faults")
    async def configure_faults(body: MockFaultConfigRequest) -> dict[str, Any]:
        if body.fail_next_n_500 is not None:
            store.fail_next_n_500 = body.fail_next_n_500
        if body.drop_next_n_after_write is not None:
            store.drop_next_n_after_write = body.drop_next_n_after_write
        if body.drop_mode is not None:
            store.drop_mode = body.drop_mode
        if body.error_500_rate is not None:
            store.error_500_rate = body.error_500_rate
        if body.drop_response_rate is not None:
            store.drop_response_rate = body.drop_response_rate
        if body.latency_ms is not None:
            store.latency_ms = body.latency_ms
        if body.enforce_rate_limit is not None:
            store.enforce_rate_limit = body.enforce_rate_limit
        if body.rate_limit_per_minute is not None:
            limiter.limit_per_minute = body.rate_limit_per_minute
        if body.unserviceable_pincodes is not None:
            store.unserviceable_pincodes = set(body.unserviceable_pincodes)
        return {
            "fail_next_n_500": store.fail_next_n_500,
            "drop_next_n_after_write": store.drop_next_n_after_write,
            "drop_mode": store.drop_mode,
            "error_500_rate": store.error_500_rate,
            "drop_response_rate": store.drop_response_rate,
            "latency_ms": store.latency_ms,
            "enforce_rate_limit": store.enforce_rate_limit,
            "rate_limit_per_minute": limiter.limit_per_minute,
        }

    @app.get("/mock/v1/_admin/stats")
    async def admin_stats() -> dict[str, Any]:
        return {
            "total_requests": store.total_requests,
            "mutation_write_count": store.mutation_write_count,
            "replayed_write_count": store.replayed_write_count,
            "injected_500_count": store.injected_500_count,
            "dropped_response_count": store.dropped_response_count,
            "active_reattempts": len(store.active_reattempts),
            "opted_out_awbs": len(store.opted_out_awbs),
        }

    @app.post("/mock/v1/_admin/reset")
    async def admin_reset() -> dict[str, str]:
        store.reset()
        limiter.reset()
        return {"status": "reset"}

    @app.exception_handler(Exception)
    async def _unhandled(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=500,
            content={"code": "MOCK_UNHANDLED_ERROR", "message": type(exc).__name__},
        )

    return app


app = create_mock_tms_app()
