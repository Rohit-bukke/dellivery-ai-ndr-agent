# Live Dellivery TMS Sandbox API Contract

**Base URL:** `https://d2fx6o52qv8n2b.cloudfront.net`
**Verified on:** `2026-12-25` (probed directly against the live sandbox with tenant `tc50b039f`).

## Authentication & Limits

- **Create tenant key:** `POST /v1/sandbox/tenants` with `{"name": "<tenant-name>"}` → `HTTP 201`:
  `{"tenant_id": "...", "api_key": "<secret>", "ndr_events": 2000}`
- **Auth header:** `Authorization: Bearer <api_key>`
- **Rate limit:** **30 requests per minute per API key** (`HTTP 429` + `Retry-After` header). Our `KeyedTokenBucketRateLimiter` caps outbound traffic at `<= 25/min` per hashed key.
- **Fault behavior:** Intermittent `HTTP 5xx` errors observed live (e.g. `GET /v1/shipments/{awb}` returned `500` once and succeeded on retry).
- **Idempotency:** Write endpoints accept `Idempotency-Key`. Replaying the same key returns `HTTP 200` with the same shipment state.
- **CRITICAL finding on duplicate reattempts:** Sending a **different** `Idempotency-Key` to `POST /v1/shipments/{awb}/reattempt` **succeeds and overwrites `next_attempt`**, appending another `REATTEMPT_SCHEDULED` timeline event! Our backend (`TMSActionService`) therefore enforces single-reschedule protection locally and reconciles via `GET /v1/shipments/{awb}` before any retry on lost responses.

## Verified Endpoints

| Method & Path | Request / Query | Verified Response / Behavior |
| --- | --- | --- |
| `GET /v1/ndr?status=open&page=1&per_page=50` | `status=open\|closed`, `page`, `per_page<=50` | `{"data": [...], "page": 1, "per_page": 2, "total": 2000, "next_page": 2}` (`next_page: null` at end) |
| `GET /v1/ndr?awb={awb}` | Direct AWB lookup (1 request) | Same envelope with `data: [{..., "status": "open"}]`, `next_page: null` |
| `GET /v1/shipments/{awb}` | Path `awb` | `{"awb", "brand", "status", "payment_mode", "cod_amount", "address", "next_attempt", "opted_out", "payment_link"?, "timeline": [{"at","event","detail"}]}` |
| `GET /v1/pincodes/{pincode}` | Path `pincode` | `{"pincode": "560038", "valid": true, "serviceable": true}` / `41102` → `valid: false, serviceable: false` / `999999` → `valid: true, serviceable: false` |
| `POST /v1/shipments/{awb}/reattempt` | `{"date":"YYYY-MM-DD","slot":"morning\|afternoon\|evening","note":"..."}` | `200` shipment snapshot (`status: "REATTEMPT_SCHEDULED"`, `next_attempt: {"date","slot"}`). Sunday returns `422 SUNDAY`. |
| `POST /v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` | `200` shipment snapshot (`address` updated, timeline `ADDRESS_UPDATED`). Unserviceable pincode returns `422 NOT_SERVICEABLE` (observed on `411001`). |
| `POST /v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` | `200` shipment snapshot (`payment_mode: "PREPAID_PENDING"`, `payment_link: "https://pay.dellivery.example/..."`, timeline `PAYMENT_LINK_SENT`). |
| `POST /v1/shipments/{awb}/rto` | `{"reason":"..."}` | `200` shipment snapshot (`status: "RTO_CONFIRMED"`, timeline `RTO_CONFIRMED`). |
| `POST /v1/shipments/{awb}/opt-out` | `{}` | `200` shipment snapshot (`opted_out: true`, timeline `CUSTOMER_OPTED_OUT`). Subsequent writes return `409 OPTED_OUT`. |
| `POST /v1/webhooks` | `{"url":"https://..."}` | Registers webhook to receive `ndr.created` events. |
| `POST /v1/sandbox/ndr` | `{"reason_code","language","customer_name"}` | `201` fresh NDR event for testing (`awb` prefixed `DLVS...`, `ndr_id` prefixed `NDRS...`). |

## Observed Timeline Events

- `DELIVERY_FAILED`
- `REATTEMPT_SCHEDULED` (`detail: "YYYY-MM-DD slot: note"`)
- `ADDRESS_UPDATED` (`detail: "<line1>, <pincode>"`)
- `PAYMENT_LINK_SENT` (`detail: "https://pay.dellivery.example/<awb>"`)
- `CUSTOMER_OPTED_OUT` (`detail: ""`)
- `RTO_CONFIRMED` (`detail: "<reason>"`)

## Error Envelope

```json
{"error": {"code": "SUNDAY | NOT_SERVICEABLE | OPTED_OUT | UNAUTHORIZED", "message": "..."}}
```

- `401 UNAUTHORIZED` — missing or invalid Bearer key
- `409 OPTED_OUT` — shipment has opted out (`Customer opted out of messages`)
- `422 SUNDAY` — `No deliveries on Sunday`
- `422 NOT_SERVICEABLE` — `We do not deliver to this pincode`
- `429` — rate limit exceeded (honor `Retry-After`)
- `5xx` — transient server error (retry with bounded backoff + jitter)

## Reconciliation Strategy

The sandbox does **not** provide a `GET /actions/by-idempotency-key/{key}` endpoint. On any ambiguous write outcome (timeout, connection drop, or `502`/`504`), `LiveTMSClient` calls **`GET /v1/shipments/{awb}`** and inspects `status`, `next_attempt`, `address`, `payment_mode`, `opted_out`, and `timeline` **before** deciding whether to retry.
