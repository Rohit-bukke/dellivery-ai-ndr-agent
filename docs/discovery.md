# Discovery Brief — Dellivery AI NDR Agent

**Project:** `dellivery-ai-ndr-agent` (5-day Forward Deployed Engineer pilot build)  
**Stakeholders:** Ritu Malhotra (Head of Last-Mile Ops), Karan (TMS Engineer), Fatima (NDR Desk Lead)

---

## 1. Problem & Business Goal

- ~**18%** of COD shipments fail on the first delivery attempt (NDR).
- A 40-person Gurugram NDR desk calls from spreadsheets and reaches only ~**35%**, often after the shipment is already marked for RTO.
- Each RTO costs the brand **INR 150–200** in two-way freight, driving brand churn.

### 4-Week Pilot Success Metrics & Demo Target

| Metric | Baseline | Target |
| --- | --- | --- |
| RTO rate (pilot brands) | 31% | **< 24%** |
| Re-attempt success rate | — | **> 70%** |
| Median time to resolve | — | **< 2 hours** |
| First outreach SLA | After RTO trigger | **< 30 min** from failed attempt |
| AI cost per rescued shipment | — | **≤ INR 10** (flag for finance if higher) |

---

## 2. Scope & Hard Constraints

**In Scope (Pilot)**
- Proactive chat outreach within 30 minutes of each NDR event in the customer's language (`en`, `hi`, `hinglish`, `ta`).
- Resolve fixable NDRs: schedule re-attempt, collect & validate corrected address, switch COD → prepaid (payment link).
- Write outcomes back to TMS safely and reliably so courier apps reflect updates on the next run.
- Ops console for the Gurugram desk: live view of every conversation, human takeover, rescued count, and cost/rescue metric.

**Non-Negotiable Constraints**
1. **No double-booking:** Every TMS write must include an `Idempotency-Key` header.
2. **TMS limits & instability:** Poll at 50/page (webhooks drop events), respect **30 req/min/key**, retry `5xx` with backoff.
3. **PII / Legal:** Never send customer phone numbers or street addresses to third-party AI logs/APIs. Redact/tokenize at the boundary.
4. **Opt-out (`STOP`):** Immediately call the TMS opt-out endpoint and never message the customer again (detect `STOP` and multilingual equivalents like `"stop bhejna band karo"`).
5. **No unauthorized promises:** Never promise refunds, discounts, or free delivery.
6. **Re-attempt window:** Today to **+3 days**, **no Sundays**, slots: `morning`, `afternoon`, `evening`.
7. **Address validation:** Require house number, landmark, and 6-digit pincode; validate via TMS pincode endpoint before writing.
8. **No spamming:** For unanswered outreach, send **1 reminder**, then hand off to ops.

---

## 3. Failure Reasons & Resolution Workflows

From `ndr_events.jsonl` (2,000 events) and `sample_conversations.jsonl` (300 gold conversations):

| `reason_code` | Event Share | Possible `gold.action` Outcomes | Resolution Workflow |
| --- | ---: | --- | --- |
| `CUSTOMER_NOT_REACHABLE` | 37.9% | `reattempt`, `redirect`, `no_reply`, `close_politely`, `opt_out` | Ask availability → confirm slot (no Sundays) → TMS re-attempt; redirect off-topic; 1 reminder then ops if silent |
| `ADDRESS_ISSUE` | 23.1% | `address_update`, `no_reply`, `opt_out` | Collect house no. + landmark + 6-digit pincode → validate via TMS pincode endpoint → confirm → TMS update |
| `FUTURE_DELIVERY_REQUESTED` | 13.5% | `reattempt` | Confirm preferred date (0–3 days, skip Sunday) & slot → TMS re-attempt |
| `CUSTOMER_REFUSED` | 13.3% | `rto`, `no_promise`, `close_politely` | Clarify gently once (family member order?); if insistent → mark RTO; refuse discount/refund promises |
| `COD_NOT_READY` | 12.2% | `prepaid`, `no_promise` | Offer online payment link via TMS (no discounts) or reschedule slot |

*Cross-cutting guardrails:* `opt_out` (immediate stop + TMS call), `close_politely` (no arguing on abuse, offer ops contact, no write-back), `redirect` (steer off-topic back to delivery), `no_promise` (never promise discount/refund).

---

## 4. Key Data Findings (Summary)

Full details in [data-analysis.md](data-analysis.md).

- **100% COD** in `ndr_events.jsonl`; `attempt_no` is 1 (49.2%) or 2 (50.7%); no `status` field.
- **`preferred_language` is `null` in 30.6% (613/2,000)** of events, and **`hinglish` never appears** there — yet **29.3%** of `sample_conversations.jsonl` are Hinglish.
- **11/55 `address_update`** gold cases contain a **truncated 5-digit pincode** (`must_reject_pincode`) that must be rejected before update.
- **400 events (20%)** occurred on Sunday `2026-12-13` — date logic must skip Sundays cleanly.
- Eval set covers only **5 of 10 brands** and has 130 unique turn sequences across 300 rows (21 `no_reply`, 15 `opt_out`).

---

## 5. Unknowns & Risks

| Risk / Unknown | Severity | Mitigation |
| --- | --- | --- |
| **TMS docs URL unreachable** from this VM (`ERR_TUNNEL_CONNECTION_FAILED` / DNS failure) | High | Confirm live OpenAPI/endpoint paths, auth, and schemas before live integration; code against a typed `TMSClient` interface + mock |
| **Double-booking under TMS 500s** | High | Persist deterministic `Idempotency-Key` locally before every write; replay-safe state machine |
| **PII leakage to LLM/logs** | High | Strip/tokenize `name`, `phone`, `address.line1` before LLM calls; mask in ops logs; keep `data/raw/` gitignored |
| **Silent `STOP` misses in Hinglish/Hindi/Tamil** | High | Deterministic pre-LLM filter + LLM intent check + persistent opt-out blocklist |
| **30 req/min rate limit bottleneck** | Medium | Centralized token bucket (≤ 25 req/min) prioritizing `opt_out` & writes over feed polling |
| **30.6% missing `preferred_language` & Hinglish replies** | Medium | Bilingual starter message or city-agnostic default; fast per-turn language detection |
| **Cost > INR 10 per rescued shipment** | Medium | Route simple intents (`STOP`, confirmation, slot parse) deterministically; track token cost per conversation in ops dashboard |

---

## 6. Evaluation Criteria (Day 5 Readiness)

- **Eval Harness:** Replay all 300 `sample_conversations.jsonl` measuring exact `gold.action` accuracy, slot/day_offset match, `address_update` extraction + `must_reject_pincode` rejection rate (11/11), `opt_out` recall (15/15, zero follow-ups), `no_promise` compliance (17/17), `close_politely` (no write-back), and `no_reply` (exactly 1 reminder → ops).
- **TMS Safety Tests:** Verify `Idempotency-Key` deduplication under injected 500s, rate-limit compliance (≤ 30/min), and Sunday exclusion.
- **Ops Visibility:** Desk screen showing live conversations, human takeover switch, rescued count, and INR cost per rescued shipment.
