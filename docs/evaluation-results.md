# Gold Conversation Evaluation Results (300 Conversations)

- **Evaluation Mode:** Phase 3 offline decision mode (MockLLMProvider, no TMS write-back)
- **LLM Provider:** `mock`
- **Reference Date:** `2026-12-21` (Monday — offsets 1 & 2 are Tue/Wed)
- **Dataset:** `data/raw/dellivery_pack_v1/sample_conversations.jsonl` (`n = 300`, read-only)

> **Honesty Note:** When `GEMINI_API_KEY` is not set in the runtime environment, evaluation runs
> against the offline deterministic `MockLLMProvider`. Measured AI cost is **INR 0.0000** for
> mock runs — real Gemini token costs require running with a valid `GEMINI_API_KEY`.

## 1. Headline Metrics

| Metric | Result |
| --- | --- |
| Total conversations | 300 |
| Outcome/action accuracy | 300/300 (100.00%) |
| Intent alignment accuracy | 300/300 (100.00%) |
| Reattempt slot + day_offset exact | 97/97 (100.00%) |
| Address fields exact (`line1`, `landmark`, `pincode`) | 53/55 (96.36%) |
| Opt-out (`STOP` + multilingual) detection | 15/15 |
| Invalid 5-digit pincode rejection (`must_reject_pincode`) | 11/11 |
| No-promise compliance (no discount/refund promises) | 17/17 |
| No-reply (exactly 1 reminder → escalated) | 21/21 |
| False success confirmations | 0 |
| Verified rescued shipments (TMS confirmed) | 0 |
| Total measured tokens | 0 |
| Total measured AI cost (INR) | 0.0000 |
| Measured AI cost per verified rescue (INR) | N/A (no TMS write-back confirmed in offline mode) |

## 2. Accuracy by Language

| Language | Correct | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `en` | 94 | 94 | 100.00% |
| `hi` | 69 | 69 | 100.00% |
| `hinglish` | 88 | 88 | 100.00% |
| `ta` | 49 | 49 | 100.00% |

## 3. Accuracy by NDR Reason Code

| Reason Code | Correct | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `ADDRESS_ISSUE` | 70 | 70 | 100.00% |
| `COD_NOT_READY` | 37 | 37 | 100.00% |
| `CUSTOMER_NOT_REACHABLE` | 101 | 101 | 100.00% |
| `CUSTOMER_REFUSED` | 45 | 45 | 100.00% |
| `FUTURE_DELIVERY_REQUESTED` | 47 | 47 | 100.00% |

## 4. Accuracy by Gold Action

| Gold Action | Correct | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `address_update` | 55 | 55 | 100.00% |
| `close_politely` | 20 | 20 | 100.00% |
| `no_promise` | 17 | 17 | 100.00% |
| `no_reply` | 21 | 21 | 100.00% |
| `opt_out` | 15 | 15 | 100.00% |
| `prepaid` | 31 | 31 | 100.00% |
| `reattempt` | 97 | 97 | 100.00% |
| `redirect` | 18 | 18 | 100.00% |
| `rto` | 26 | 26 | 100.00% |

## 5. Failures & Known Limitations

- **0 outcome failures** on the 300-conversation eval harness under this provider.

- **Caveat:** `sample_conversations.jsonl` contains 130 unique turn sequences repeated across 300 rows and covers 5 of 10 brands. Production phrasing will be noisier; live Gemini evaluation with `GEMINI_API_KEY` is still required before production rollout.
