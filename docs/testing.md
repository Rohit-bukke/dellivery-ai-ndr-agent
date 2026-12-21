# Testing — Dellivery AI NDR Agent (Phase 2)

## 1. Automated Test Suite

Tests live under `tests/` and support both:
- **PostgreSQL 16** (set `TEST_DATABASE_URL=postgresql+psycopg://...`)
- **In-memory SQLite** (default fallback with `PRAGMA foreign_keys=ON` for rapid iteration)

### Test Modules

| File | Coverage |
| --- | --- |
| `tests/test_models.py` | Unique `idempotency_key`, all 4 durable `TMSAction` states (`PENDING`/`CONFIRMED`/`FAILED`/`UNKNOWN`), invalid state check constraint, brand constraints, unique `(ndr_event_id, channel)`, negative COD rejection, cascade deletes |
| `tests/test_pagination.py` | Multi-page 50/page NDR sync, `page_size` capped at 50, idempotent re-sync skipping duplicates |
| `tests/test_rate_limiting.py` | Client `TokenBucketRateLimiter` deterministic refill/wait, Mock TMS 30 req/min sliding window returning HTTP `429` + `Retry-After` |
| `tests/test_retries.py` | Bounded exponential backoff (`0.5s`, `1.0s`) recovering from transient HTTP `500`s, exhaustion transitioning action to `FAILED` with zero writes committed |
| `tests/test_idempotency.py` | `idempotency_key` durably committed as `PENDING` *before* remote HTTP call, missing header rejected (`400`), exact replay deduplicated (`replayed: true`), mismatched payload rejected (`409`), duplicate distinct re-attempt blocked (`409`) |
| `tests/test_lost_response.py` | Simulated `504` lost response after successful remote write marks `UNKNOWN` with zero blind retries; `httpx.ReadTimeout` during mutation marks `UNKNOWN`; subsequent retry blocked with `AmbiguousActionStateError` |
| `tests/test_reconciliation.py` | Reconciling `UNKNOWN` found remotely transitions `UNKNOWN → CONFIRMED` without a second write; reconciling `UNKNOWN` absent remotely transitions `UNKNOWN → FAILED` (`RECONCILED_NOT_FOUND`) enabling controlled retry with the same key |
| `tests/test_pincode.py` | Rejects all 6 truncated 5-digit pincodes found in `sample_conversations.jsonl` (`40002`, `11001`, `41102`, `64101`, `80001`, `22601`), rejects unserviceable pincode (`999999`) before write, accepts serviceable pincode (`560038`) |
| `tests/test_pii_redaction.py` | Scrubs phone numbers (`+91`, hyphens, raw 10-digit), customer names, and street addresses in text (without swallowing `pincode 560038`), recursive nested dict name harvesting while preserving `items[].name`, `PIIRedactionFilter` + `RedactingJSONFormatter` |
| `tests/test_scheduling.py` | Today..+3 day window, Sunday exclusion across Fri/Sat/Sun (with `next_available_date`), invalid slot rejection, day-offset Sunday rejection |
| `tests/test_api_smoke.py` | `/health`, `/ready`, brand CRUD, `/api/v1/ndr-events/sync`, PII-minimized `ShipmentRead`, conversation persistence, confirmed `OPT_OUT` blocking outbound agent messages (`409 CUSTOMER_OPTED_OUT`), shipment timeline audit trail |

---

## 2. Actual Verified Execution Results

Executed on 2026-12-21 in this environment (Python 3.12.16, pytest 8.4.2, PostgreSQL 16 Alpine via Docker):

| Check | Command | Actual Result |
| --- | --- | --- |
| Ruff lint | `.venv/bin/ruff check app mock_tms tests alembic` | **Pass** — `All checks passed!` (0 errors) |
| Alembic round-trip (SQLite) | `DATABASE_URL=sqlite:////tmp/alembic_verify.db .venv/bin/alembic upgrade head && ... downgrade base && ... upgrade head` | **Pass** — clean upgrade, downgrade, re-upgrade |
| Alembic round-trip (PostgreSQL 16) | `DATABASE_URL=postgresql+psycopg://... .venv/bin/alembic upgrade head && ... downgrade base && ... upgrade head` | **Pass** — clean transactional DDL upgrade, downgrade, re-upgrade |
| Pytest (SQLite) | `.venv/bin/pytest -v` | **34 passed, 0 failed, 1 warning** (6.32s) |
| Pytest (PostgreSQL 16) | `TEST_DATABASE_URL=postgresql+psycopg://... .venv/bin/pytest -q` | **34 passed, 0 failed, 1 warning** (22.93s) |
| Docker Compose validation | `docker compose config --quiet` | **Pass** — valid Compose file |

The single warning is Starlette's upstream deprecation notice (`Using httpx with starlette.testclient is deprecated; install httpx2 instead`).

---

## 3. Known Testing Gaps

- **No live TMS sandbox tests:** `https://d1koyi9gmfyw6w.cloudfront.net/` was unreachable, so tests exercise `mock_tms` only.
- **No concurrent multi-worker load test:** `TokenBucketRateLimiter` and `MockTMSStore` are thread-safe, not yet tested under multi-process Postgres contention.
- **Docker image build not executed end-to-end:** `docker compose config --quiet` was validated and `postgres:16-alpine` was pulled and tested directly; building the `Dockerfile` app image was not run in this session.
