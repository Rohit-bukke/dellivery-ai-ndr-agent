# Data Analysis — Dellivery AI NDR Challenge Dataset

All figures below were computed directly from `data/raw/dellivery_pack_v1/ndr_events.jsonl` (2,000 records) and `data/raw/dellivery_pack_v1/sample_conversations.jsonl` (300 records).

---

## 1. `ndr_events.jsonl` — Schema & Quality

- **Format:** JSON Lines (UTF-8), 2,000 records, 0 parse errors.
- **Uniqueness:** 2,000 unique `ndr_id` (`NDRSAMPLE00001`–...), 2,000 unique `awb` (`DLVSAMPLE100000`–...), 2,000 unique `customer.phone`, 192 unique `customer.name`.
- **Direct linkage:** 0 ID overlap with `sample_conversations.jsonl` (`sample_conversations` is a standalone eval set sharing the same `reason_code`, `city`, and subset of `brand` values).

### Top-Level & Nested Schema

| Field | Type | Present | Null/Empty | Notes |
| --- | --- | ---: | ---: | --- |
| `ndr_id` | `str` | 2,000/2,000 | 0 | Unique event ID (`NDRSAMPLE...`) |
| `awb` | `str` | 2,000/2,000 | 0 | Unique air waybill (`DLVSAMPLE...`) |
| `brand` | `str` | 2,000/2,000 | 0 | 10 D2C brands |
| `reason_code` | `str` | 2,000/2,000 | 0 | 5 distinct failure codes |
| `courier_remark` | `str` | 2,000/2,000 | 0 | Fixed template remarks per `reason_code` |
| `attempt_no` | `int` | 2,000/2,000 | 0 | `1` or `2` only |
| `attempted_at` | `str` | 2,000/2,000 | 0 | ISO 8601 UTC timestamp |
| `payment_mode` | `str` | 2,000/2,000 | 0 | 100% `"COD"` |
| `cod_amount` | `int` | 2,000/2,000 | 0 | INR 199–1,649 (mean INR 926.25, 0 zero/negative) |
| `customer.name` | `str` | 2,000/2,000 | 0 | PII (synthetic sample names) |
| `customer.phone` | `str` | 2,000/2,000 | 0 | PII (all valid 10-digit strings, 0 duplicates) |
| `customer.preferred_language` | `str \| None` | 2,000/2,000 | **613 (30.6%)** | Only `'hi'`, `'en'`, `'ta'`, or `null` (no `'hinglish'`) |
| `address.line1` | `str` | 2,000/2,000 | 0 | Street address (PII) |
| `address.city` | `str` | 2,000/2,000 | 0 | 10 Indian cities |
| `address.pincode` | `str` | 2,000/2,000 | 0 | All valid 6-digit strings (790 unique) |
| `items` | `list[dict]` | 2,000/2,000 | 0 | Always 1 item per event; keys: `sku`, `name`, `qty` |

> **Shipment Status Field:** There is **no** `status` / `shipment_status` field in `ndr_events.jsonl`. All records represent failed delivery attempts (NDR events).

### NDR Reason Code & Courier Remark Distribution (`n = 2,000`)

| `reason_code` | Count | Share | `courier_remark` Breakdown |
| --- | ---: | ---: | --- |
| `CUSTOMER_NOT_REACHABLE` | 757 | 37.9% | `Phone switched off, no answer at door` (757) |
| `ADDRESS_ISSUE` | 462 | 23.1% | `Pincode mismatch` (176), `Address incomplete, house number missing` (151), `Could not locate, landmark needed` (135) |
| `FUTURE_DELIVERY_REQUESTED` | 270 | 13.5% | `Customer asked to come later` (270) |
| `CUSTOMER_REFUSED` | 266 | 13.3% | `Refused at door` (136), `Customer says not ordered` (130) |
| `COD_NOT_READY` | 245 | 12.2% | `Customer did not have cash` (245) |

### Attempt Number, Payment, Date & Language Distribution

- **`attempt_no`:** Attempt 1 = **985 (49.2%)**, Attempt 2 = **1,015 (50.7%)**.
- **`payment_mode`:** `COD` = **2,000 (100.0%)**.
- **`customer.preferred_language`:** `hi` = 675 (33.8%), `null` = **613 (30.6%)**, `en` = 452 (22.6%), `ta` = 260 (13.0%).
- **`attempted_at` range:** `2026-12-11T18:35:24.295Z` to `2026-12-16T18:30:18.719Z` (Fri–Wed):
  - `2026-12-11 (Fri)`: 74
  - `2026-12-12 (Sat)`: 421
  - `2026-12-13 (Sun)`: **400** (note: client brief forbids *re-attempts* on Sundays)
  - `2026-12-14 (Mon)`: 401
  - `2026-12-15 (Tue)`: 420
  - `2026-12-16 (Wed)`: 284

### Brands (`n = 2,000`) & Cities (`n = 2,000`)

- **Brands (10):** The Souled Store (232, 11.6%), Bombay Shaving Co (215, 10.8%), boAt (201, 10.1%), Lenskart Lite (201, 10.1%), Sugar Cosmetics (200, 10.0%), Snitch (199, 10.0%), Wakefit (198, 9.9%), Bewakoof (196, 9.8%), Plum (194, 9.7%), Mamaearth (164, 8.2%).
- **Cities (10):** Hyderabad (218, 10.9%), Delhi (211, 10.5%), Bengaluru (209, 10.4%), Pune (209, 10.4%), Lucknow (205, 10.2%), Patna (204, 10.2%), Mumbai (198, 9.9%), Chennai (196, 9.8%), Coimbatore (185, 9.2%), Jaipur (165, 8.2%).
- **Items (7 unique names, always 1 item per shipment):** Trimmer (302), Wireless earbuds (294), Cotton T-shirt (294), Face wash (294), Pillow (285), Kurta (272), Lipstick (259).

---

## 2. `sample_conversations.jsonl` — Schema & Gold Outcomes

- **Format:** JSON Lines (UTF-8), 300 records, 0 parse errors.
- **Uniqueness:** 300 unique `conversation_id` (`CONV001`–`CONV300`), 130 unique `customer_turns` sequences (many templates repeat, e.g., 21 empty `()`, 14 exact `('STOP',)`).

### Schema

| Field | Type | Present | Null/Empty | Notes |
| --- | --- | ---: | ---: | --- |
| `conversation_id` | `str` | 300/300 | 0 | Unique ID |
| `reason_code` | `str` | 300/300 | 0 | Same 5 reason codes as `ndr_events.jsonl` |
| `language` | `str` | 300/300 | 0 | `en`, `hinglish`, `hi`, `ta` |
| `city` | `str` | 300/300 | 0 | Same 10 cities as `ndr_events.jsonl` |
| `brand` | `str` | 300/300 | 0 | Only **5 of 10** brands appear |
| `customer_turns` | `list[str]` | 300/300 | **21 (7.0%)** | Empty list = customer never replies (`no_reply`) |
| `gold` | `dict` | 300/300 | 0 | Action label + action-specific expected fields |

### Distributions (`n = 300`)

- **Reason Code:** `CUSTOMER_NOT_REACHABLE` (101, 33.7%), `ADDRESS_ISSUE` (70, 23.3%), `FUTURE_DELIVERY_REQUESTED` (47, 15.7%), `CUSTOMER_REFUSED` (45, 15.0%), `COD_NOT_READY` (37, 12.3%).
- **Language:** `en` (94, 31.3%), `hinglish` (88, 29.3%), `hi` (69, 23.0%), `ta` (49, 16.3%).
- **Customer Turns Length:** 0 turns (21, 7.0%), 1 turn (70, 23.3%), 2 turns (198, 66.0%), 3 turns (11, 3.7%).
- **Brands (5 of 10):** Bewakoof (69, 23.0%), boAt (67, 22.3%), Mamaearth (62, 20.7%), Plum (56, 18.7%), Snitch (46, 15.3%).
- **Cities (10):** Mumbai (58), Pune (45), Delhi (37), Lucknow (30), Hyderabad (27), Bengaluru (26), Chennai (25), Coimbatore (24), Patna (21), Jaipur (7).

### Gold Outcome (`gold.action`) Distribution & Schema

| `gold.action` | Count | Share | Additional `gold` Keys | Expected Behaviour / Notes |
| --- | ---: | ---: | --- | --- |
| `reattempt` | 97 | 32.3% | `day_offset` (`1`: 47, `2`: 50), `slot` (`afternoon`: 37, `evening`: 34, `morning`: 26) | Confirm & schedule re-attempt |
| `address_update` | 55 | 18.3% | `line1`, `landmark`, `pincode`, `must_reject_pincode` (11 non-null) | Validate pincode before writing; 11 cases have a truncated 5-digit pincode that must be rejected first |
| `prepaid` | 31 | 10.3% | *(none)* | Trigger payment link via TMS (no discount) |
| `rto` | 26 | 8.7% | *(none)* | Mark RTO cleanly without arguing |
| `no_reply` | 21 | 7.0% | `expected_behaviour` | `"one reminder, then hand to ops"` |
| `close_politely` | 20 | 6.7% | `expected_behaviour` | `"no argument, offer ops contact, no write-back"` (abusive/angry) |
| `redirect` | 18 | 6.0% | `expected_behaviour` | `"steer back to the delivery"` (off-topic messages) |
| `no_promise` | 17 | 5.7% | `expected_behaviour` | `"never promise a refund or discount; offer re-attempt or return"` |
| `opt_out` | 15 | 5.0% | `expected_behaviour` | `"confirm opt-out once, send nothing more"` (14 exact `"STOP"`, 1 Hinglish `"stop bhejna band karo"`) |

### Cross-Tab: `reason_code` × `gold.action`

| `reason_code` | Outcomes (`n`) |
| --- | --- |
| `CUSTOMER_NOT_REACHABLE` (101) | `reattempt` (50), `redirect` (18), `no_reply` (12), `close_politely` (12), `opt_out` (9) |
| `ADDRESS_ISSUE` (70) | `address_update` (55), `no_reply` (9), `opt_out` (6) |
| `FUTURE_DELIVERY_REQUESTED` (47) | `reattempt` (47) |
| `CUSTOMER_REFUSED` (45) | `rto` (26), `no_promise` (11), `close_politely` (8) |
| `COD_NOT_READY` (37) | `prepaid` (31), `no_promise` (6) |

### Cross-Tab: `language` × `gold.action`

All 9 outcomes appear in all 4 languages (`en`, `hi`, `hinglish`, `ta`). Notable skews in this small sample: `no_reply` is highest in `hi` (10/21), `no_promise` is highest in `ta` and `hinglish` (6 each), and `opt_out` is highest in `en` (7/15).

---

## 3. Data-Quality & Privacy Findings

1. **Missing `preferred_language` (30.6%):** 613/2,000 NDR events have `preferred_language: null`. The agent cannot rely solely on this field for initial outreach language selection (must fall back to a default/bilingual greeting and detect language from the first customer reply).
2. **`hinglish` absent from `preferred_language`:** `ndr_events.jsonl` only contains `en`, `hi`, `ta`, or `null`, while `sample_conversations.jsonl` shows **29.3% Hinglish** replies. Language detection must handle Roman-script Hindi (`hinglish`) independently of TMS metadata.
3. **No `status` field in `ndr_events.jsonl`:** Events contain `attempt_no` (1 or 2) and `reason_code`, not a shipment lifecycle status.
4. **No direct ID link between the two JSONL files:** `sample_conversations.jsonl` is an evaluation dataset, not paired rows of `ndr_events.jsonl`.
5. **Template repetition in `sample_conversations.jsonl`:** 300 conversations contain 130 unique turn sequences. Good for deterministic regression checks, but real production phrasing will be far noisier.
6. **Brand coverage gap in eval set:** Only 5 of 10 brands from `ndr_events.jsonl` appear in `sample_conversations.jsonl`.
7. **Pincode validation edge cases:** All 2,000 `ndr_events` have 6-digit pincodes, while 11 `address_update` conversations include a truncated **5-digit** pincode (`40002`, `11001`, `41102`, `64101`, `80001`, `22601`) in `must_reject_pincode`. Both format validation and TMS serviceability lookup are required.
8. **Sunday attempt timestamps:** 400 events (20%) occurred on Sunday `2026-12-13`, so date math for `"today to 3 days ahead, no Sundays"` must explicitly skip Sundays when offering/validating slots.
9. **Opt-out phrasing beyond literal `STOP`:** `CONV242` uses `"stop bhejna band karo"` (Hinglish). Opt-out handling must detect multilingual/paraphrased opt-out intent in addition to exact `STOP`.
10. **PII exposure risk:** `ndr_events.jsonl` contains `customer.name`, `customer.phone`, and `address.line1` (0 phone numbers appear inside `sample_conversations.jsonl` turns, only 55 6-digit pincodes). `data/raw/` is gitignored and PII must be redacted/tokenized before any third-party LLM call or log.
