# Local Mock TMS Contract (`/mock/v1/...`)

> **CRITICAL DISCLAIMER:** Every endpoint path, header, and JSON schema below belongs **exclusively to the local `mock_tms` simulator**. They are **NOT** the real Dellivery TMS sandbox API contracts (`https://d1koyi9gmfyw6w.cloudfront.net/` could not be reached from this environment; see [tms-api-analysis.md](tms-api-analysis.md)).

---

## 1. Confirmed Constraints Simulated

| Challenge-Pack Constraint | Mock TMS Simulation |
| --- | --- |
| Paginated NDR feed (50/page) | `GET /mock/v1/ndr-events?page=1&page_size=50` (hard-capped at `<= 50`) |
| 30 requests/minute per key | Sliding 60-second window per `X-API-Key`; returns `HTTP 429` + `Retry-After` |
| Intermittent HTTP 500s | Env `MOCK_TMS_ERROR_500_RATE` or deterministic `fail_next_n_500` admin knob |
| Pincode serviceability check | `GET /mock/v1/pincodes/{pincode}` rejects non-6-digit & unserviceable pincodes |
| Mandatory `Idempotency-Key` | All mutation routes reject missing header (`400`), dedupe exact replays (`replayed: true`), and return `409` if key is reused with a different payload |
| Double-booking prevention | Blocks a second distinct `REATTEMPT` on the same `ndr_id` with `HTTP 409` |
| Timeout / lost response after write | Commits mutation to store first, then returns `HTTP 504` (`MOCK_LOST_RESPONSE_AFTER_WRITE`) |

Data seeding: Reads `data/raw/dellivery_pack_v1/ndr_events.jsonl` **read-only** (never modifies raw files). If unavailable (e.g., clean CI without raw dataset), falls back to 2 synthetic events.

---

## 2. Mock Endpoints Reference

Authentication on non-health, non-admin routes: `X-API-Key: <key>` (mock-only header; real auth header is unverified).

| Method & Path | Headers | Purpose |
| --- | --- | --- |
| `GET /mock/v1/health` | — | Liveness check + seeded count |
| `POST /mock/v1/auth/tenants` | — | Generates a local mock API key |
| `GET /mock/v1/ndr-events` | `X-API-Key` | Query `page` (>=1), `page_size` (1..50) |
| `GET /mock/v1/pincodes/{pincode}` | `X-API-Key` | Returns `{pincode, serviceable, city, reason}` |
| `POST /mock/v1/ndr-events/{ndr_id}/reattempt` | `X-API-Key`, `Idempotency-Key` | Body: `{delivery_date, slot, notes?}`; rejects Sundays (`422`) |
| `POST /mock/v1/ndr-events/{ndr_id}/address-update` | `X-API-Key`, `Idempotency-Key` | Body: `{line1, landmark, pincode, city?}`; rejects bad/unserviceable pincode (`422`) |
| `POST /mock/v1/ndr-events/{ndr_id}/prepaid-link` | `X-API-Key`, `Idempotency-Key` | Body: `{send_sms}` |
| `POST /mock/v1/ndr-events/{ndr_id}/rto` | `X-API-Key`, `Idempotency-Key` | Body: `{reason}` |
| `POST /mock/v1/ndr-events/{ndr_id}/opt-out` | `X-API-Key`, `Idempotency-Key` | Body: `{reason}` |
| `GET /mock/v1/actions/by-idempotency-key/{key}` | `X-API-Key` | Mock reconciliation lookup (`404` if absent) |
| `GET /mock/v1/ndr-events/{ndr_id}/actions` | `X-API-Key` | Lists mock mutations recorded for an NDR |

### Mock-Only Fault Injection & Admin Routes (not rate-limited)

- `POST /mock/v1/_admin/faults` — update `fail_next_n_500`, `drop_next_n_after_write`, `error_500_rate`, `drop_response_rate`, `latency_ms`, `enforce_rate_limit`, `rate_limit_per_minute`, `unserviceable_pincodes`.
- `GET /mock/v1/_admin/stats` — counters (`total_requests`, `mutation_write_count`, `replayed_write_count`, `injected_500_count`, `dropped_response_count`).
- `POST /mock/v1/_admin/reset` — resets store mutations and fault flags while keeping seeded events.

---

## 3. Swapping to the Real Sandbox Later

Once `https://d1koyi9gmfyw6w.cloudfront.net/` is inspected:
1. Document the verified endpoints, auth scheme, pagination params, error shapes, and reconciliation/status endpoint in `docs/tms-api-analysis.md`.
2. Implement `LiveSandboxTMSClient` satisfying `TMSClient` (`app/integrations/tms/contracts.py`).
3. Note: If the real TMS lacks a lookup-by-idempotency-key endpoint, reconciliation must adapt to the real shipment/NDR GET endpoint (or keep `UNKNOWN` flagged for ops desk review).
