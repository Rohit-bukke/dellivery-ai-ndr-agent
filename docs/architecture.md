# Architecture — Dellivery AI NDR Agent (Phase 2)

## 1. Scope & Guiding Principles

Phase 2 establishes the modular **FastAPI + SQLAlchemy 2.x + PostgreSQL + Alembic** backend foundation and an isolated **local Mock TMS** service (`mock_tms/`). The frontend ops console and AI conversation engine are intentionally deferred to later phases.

Design principles:
- **Modular monolith:** Clear layered boundaries inside a single FastAPI codebase (no microservices, Kafka, LangGraph, or TypeScript).
- **Contract isolation:** Business services depend on the abstract `TMSClient` protocol (`app/integrations/tms/contracts.py`), never on raw HTTP paths. When the live TMS sandbox documentation (`https://d1koyi9gmfyw6w.cloudfront.net/`) is reachable, a new adapter can be added behind `TMSClient` without rewriting services or models.
- **Durable safety before external I/O:** Every mutating TMS intent is committed locally with its `idempotency_key` in state `PENDING` *before* any outbound HTTP call.
- **Privacy by default:** Raw customer names, phone numbers, and street addresses are excluded from logs, timeline events, redacted payloads, and API read responses.

---

## 2. Layered Component Layout

```text
app/
├── main.py                  # FastAPI factory, lifespan, error registration, routers
├── api/
│   ├── deps.py              # Dependency injection (DB session, Settings, TMSClient, services)
│   ├── error_handlers.py    # Structured JSON error mapping (PII-scrubbed, no stack traces)
│   └── v1/                  # Versioned REST endpoints (/health, /ready, /api/v1/*)
├── core/
│   ├── config.py            # Pydantic BaseSettings from environment variables
│   ├── database.py          # SQLAlchemy 2.x engine, session factory, Base
│   ├── exceptions.py        # Domain & TMS exception hierarchy
│   ├── logging.py           # JSON formatter + automatic PIIRedactionFilter
│   └── scheduling.py        # 0..3 day window, slots, Sunday exclusion (IST)
├── security/
│   ├── pii.py               # Reusable PIIRedactor (names, phones, addresses, nested dicts)
│   └── hashing.py           # Canonical SHA-256 payload hashes, idempotency keys, phone hash
├── models/                  # 7 SQLAlchemy 2.x ORM models + enums + mixins
├── schemas/                 # Pydantic request/response contracts (PII-minimized)
├── repositories/            # Data-access layer per aggregate
├── integrations/tms/
│   ├── contracts.py         # Neutral TMSClient protocol and DTOs
│   ├── rate_limiter.py      # Outbound thread-safe token bucket (<= 25 req/min default)
│   ├── retry.py             # Bounded exponential backoff with jitter + Retry-After
│   └── mock_client.py       # HTTPX adapter targeting mock_tms (/mock/v1/...)
└── services/
    ├── ndr_ingestion_service.py  # Paginated feed sync (50/page) + idempotent upsert
    ├── tms_action_service.py     # Durable mutation lifecycle + pincode/schedule guards + reconciliation
    ├── shipment_service.py       # Shipment queries, timeline, conversation foundation + opt-out block
    └── brand_service.py          # BrandConfiguration CRUD

mock_tms/                    # Standalone FastAPI simulator (/mock/v1/...)
```

---

## 3. Data & Control Flows

### 3.1 Paginated NDR Ingestion
1. `POST /api/v1/ndr-events/sync` invokes `NDRIngestionService.sync_all_pages(page_size=50)`.
2. `MockTMSClient.fetch_ndr_page` acquires a token from the outbound `TokenBucketRateLimiter` (default ceiling 25 req/min — safety margin below the 30 req/min limit) and retries explicit `5xx`/`429` responses with exponential backoff.
3. Each event is persisted idempotently by unique `ndr_id`: creates/updates `BrandConfiguration` and `Shipment`, inserts `NDREvent` with a PII-redacted snapshot, and appends `NDR_EVENT_INGESTED` to `ShipmentTimelineEvent`.

### 3.2 Durable TMS Mutation Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING: Persist intent + idempotency_key BEFORE HTTP write
    PENDING --> CONFIRMED: TMS 2xx confirmation
    PENDING --> FAILED: Non-retryable 4xx OR exhausted explicit 5xx/429
    PENDING --> UNKNOWN: Timeout / ReadTimeout / RemoteProtocolError / HTTP 504
    UNKNOWN --> CONFIRMED: Reconcile lookup finds remote action (no duplicate write)
    UNKNOWN --> FAILED: Reconcile lookup confirms absent remotely
    FAILED --> PENDING: Controlled retry with same idempotency_key
```

Key safety rules enforced in `TMSActionService`:
- **Re-attempt scheduling:** Validated locally against `BrandConfiguration` (`today` to `+max_reattempt_days`, `no_sunday_delivery=True`, `allowed_slots`). Rejections raise HTTP 422 before creating a `TMSAction`.
- **Address updates:** Validate 6-digit format locally, then call `tms_client.check_pincode(pincode)` before creating a mutation intent.
- **No double-booking:** Rejects creating a second distinct `REATTEMPT` when one is already `PENDING`, `UNKNOWN`, or `CONFIRMED` for that shipment.
- **Ambiguous outcomes:** Timeouts, dropped streams, and HTTP `504` responses **immediately** abort retries and mark `TMSAction.state = UNKNOWN`. Re-invoking the mutation raises `AmbiguousActionStateError` (HTTP 409) until `reconcile_action()` runs.
- **Opt-out (`STOP`):** Once `OPT_OUT` is confirmed, `shipment.opted_out = True` and `ShipmentService.append_message` blocks outbound non-system messages with `CustomerOptedOutError` (HTTP 409).

---

## 4. Security & Privacy Architecture

- **Application logs:** `configure_logging()` attaches both `PIIRedactionFilter` and `RedactingJSONFormatter` to the root handler, scrubbing phone numbers, known customer names, and street address patterns from both formatted messages and `extra` dicts.
- **Read API minimization:** `ShipmentRead` exposes `customer_phone_hash`, `address_city`, and `address_pincode` instead of raw `customer_name`, `customer_phone`, or `address_line1`.
- **At-rest notes:** `shipments` stores operational `customer_name`, `customer_phone`, and `address_line1` (needed for future channel delivery), while `ndr_events.raw_payload_redacted`, `messages.content_redacted`, `tms_actions.request_payload_redacted`, `tms_actions.response_payload_redacted`, and `shipment_timeline_events` store redacted copies only. Column-level encryption / vaulting is not implemented yet in Phase 2 (see limitations).
- **Git hygiene:** `.gitignore` excludes `data/raw/`, `*.zip`, `.env*`, keys, logs, and local DB files.

---

## 5. Known Limitations

1. **Unverified live TMS contract:** `https://d1koyi9gmfyw6w.cloudfront.net/` could not be reached in this environment, so `TMS_MODE=live` is intentionally unimplemented (`NotImplementedError`).
2. **In-process rate limiter:** `TokenBucketRateLimiter` is thread-safe inside one API worker process. Multi-replica deployments will need a shared limiter (e.g., Redis or PostgreSQL advisory lock).
3. **No background scheduler yet:** NDR polling and `UNKNOWN` reconciliation are exposed via REST endpoints (`POST /api/v1/ndr-events/sync`, `POST /api/v1/actions/reconcile-unknown`) rather than a cron/worker loop.
4. **No authentication on backend API routes yet:** Operator/admin auth (RBAC/JWT/API key) must be added before exposing the FastAPI service beyond localhost.
5. **No column-level encryption yet:** Raw operational contact columns in `shipments` should be encrypted at rest in production.
