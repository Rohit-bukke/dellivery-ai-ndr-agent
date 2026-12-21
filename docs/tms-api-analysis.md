# TMS API Analysis — Dellivery Sandbox

## 1. Documentation Access Status

**Target URL:** `https://d1koyi9gmfyw6w.cloudfront.net/`

This URL **could not be reached** from this remote environment:

| Method | Result |
| --- | --- |
| `google:browse` | Failed — site content could not be accessed |
| `curl -sS -i -L https://d1koyi9gmfyw6w.cloudfront.net/` | `curl: (6) Could not resolve host: d1koyi9gmfyw6w.cloudfront.net` |
| Built-in browser subagent | Failed — `ERR_TUNNEL_CONNECTION_FAILED` (no HTTP status returned) |

Per discovery rules, **no API endpoints, request schemas, response schemas, or test results have been invented.** Everything below separates (a) facts explicitly confirmed in the downloaded challenge pack from (b) details that remain **unverified** until the docs page is reachable.

---

## 2. Facts Confirmed in the Challenge Pack

Sources: `data/raw/dellivery_pack_v1/README.md`, `client_brief.md`, `kickoff_transcript.md`.

| Area | Confirmed Detail | Source |
| --- | --- | --- |
| Base URL | `https://d1koyi9gmfyw6w.cloudfront.net` (docs at `/`) | `README.md` |
| Tenant Key Creation | `POST /v1/sandbox/tenants` | `README.md` |
| NDR Feed | Paginated polling endpoint, **50 events per page**. A webhook exists, **but drops events sometimes**, so polling is mandatory. | `kickoff_transcript.md` (Karan) |
| Rate Limit | **30 requests/minute per API key** (legacy constraint). | `kickoff_transcript.md` (Karan) |
| Reliability / Failure Behavior | Slow and **returns HTTP 500s sometimes**; retries are required. | `client_brief.md`, `kickoff_transcript.md` |
| Idempotency | Write calls **must include an `Idempotency-Key` header** for server-side deduplication. Without it, retries create duplicate courier runs (double-booked re-attempts penalize couriers). | `client_brief.md`, `kickoff_transcript.md` |
| Pincode Validation | A **pincode endpoint** exists and must be called **before** updating an address. Unserviceable/invalid pincodes are rejected by the TMS. | `kickoff_transcript.md` (Fatima, Karan) |
| Supported Write Operations (conceptual) | (1) Re-attempt scheduling (today to +3 days, no Sundays, slots: `morning`, `afternoon`, `evening`), (2) Address update (house number, landmark, validated pincode), (3) COD-to-prepaid switch (TMS sends payment link), (4) Mark RTO, (5) Opt-out (`STOP`) | `client_brief.md`, `kickoff_transcript.md` |

---

## 3. Unverified Details (Must Inspect Once Docs Are Accessible)

Because `https://d1koyi9gmfyw6w.cloudfront.net/` was unreachable from this environment, the following items are **unknown / unverified** and must be confirmed directly against the live docs before implementing the TMS adapter:

1. **Authentication:** Exact header name/scheme (e.g., `Authorization: Bearer ...` vs `X-API-Key`), response body of `POST /v1/sandbox/tenants`, and whether tenant keys expire or can be reset.
2. **Exact Endpoint Paths & Methods:**
   - NDR feed polling path and query parameters (`page`/`limit` vs `cursor`, `since`/`updated_after` filtering).
   - Webhook registration endpoint, payload schema, and signature verification header (if any).
   - Re-attempt scheduling endpoint path and request/response schemas (date format, slot enum casing, `ndr_id` vs `awb`).
   - Pincode serviceability endpoint path, query/path param, and response schema.
   - Address update endpoint path and request/response schemas.
   - Prepaid / payment-link trigger endpoint path and request/response schemas.
   - Mark RTO endpoint path and request/response schemas.
   - Opt-out (`STOP`) endpoint path and request/response schemas.
   - Conversation/audit log write-back endpoint (if any).
3. **Rate-Limit Headers & Error Format:** Exact 429 response body, `Retry-After` header presence, 500/503/504 error JSON structure, and 4xx validation error codes for unserviceable pincodes or invalid dates.
4. **Pagination Termination:** Whether pagination returns `next_cursor`, `has_more`, `total`, or an empty `items` array.
5. **Idempotency Semantics:** TTL of `Idempotency-Key`, expected status code on replay (e.g., `200` vs `409`), and whether conflicting payloads with the same key are rejected.
6. **Sandbox Latency & Failure Rate:** Empirical timeout thresholds and 500 rates (not yet measured).

---

## 4. Recommended TMS Client Design (Contract-Agnostic)

Until the live OpenAPI/HTML docs are inspected, isolate all TMS access behind a single typed `TMSClient` interface so the rest of the app stays decoupled:

- **Rate Limiter:** Token bucket capped at ≤ 25–28 req/min per key (headroom below the 30 req/min limit), prioritizing write/opt-out calls over background feed polls.
- **Retry Policy:** Exponential backoff + jitter for `5xx`, timeouts, and `429` (honoring `Retry-After` if present). Never blindly retry `4xx` validation errors.
- **Mandatory Idempotency:** Deterministic `Idempotency-Key` per `(ndr_id, action, payload_hash)` persisted locally *before* sending every write request.
- **Polling + Reconciliation:** Poll the NDR feed page-by-page (50/page) with local cursor/watermark tracking and deduplication by `ndr_id`; treat webhooks (if enabled later) as optional low-latency hints only.
- **Dry-Run / Mock Adapter:** Build a local mock TMS matching the confirmed constraints (50/page, 30 req/min, injectable 500s, idempotency check, pincode check) so development and evals proceed safely once real schemas are fetched.
