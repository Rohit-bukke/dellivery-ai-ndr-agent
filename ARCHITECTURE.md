# Architecture — Dellivery AI NDR Agent

> Detailed module documentation also lives in [docs/architecture.md](docs/architecture.md), [docs/database-design.md](docs/database-design.md), [docs/tms-sandbox.md](docs/tms-sandbox.md), and [docs/evaluation-results.md](docs/evaluation-results.md).

## High-Level System Flow

```mermaid
flowchart LR
    TMS["Dellivery TMS Sandbox\n(d2fx6o52qv8n2b.cloudfront.net)\n+ Local Mock TMS"]
    HOOK["Auto-Intake Poller &\nSigned Webhook (/webhooks/ndr)"]
    EVAL["Automated Evaluator\n(/api/eval/conversations...)"]
    CHAT["WhatsApp-Style Customer\nWeb Chat (/?view=chat&awb=...)"]
    OPS["Operations Console\n(React + Vite, RBAC, 10s Auto-Refresh)"]
    HARNESS["AI Eval Harness &\nSafety Red-Team (/eval-harness)"]

    API["FastAPI Modular Monolith (app/)"]
    ENG["Deterministic State Machine\n+ Per-Brand Policy Engine"]
    GUARD["Pre-LLM Guardrails\n(STOP, Injection, Abuse, No-Promise)"]
    PII["PII Redactor\n(Mask Name / Phone / Street)"]
    LLM["LLMProvider\n(Gemini 3.8 Flash / Mock Fallback)"]
    ACT["TMSActionService\n(Idempotency + Reconcile)"]
    CLIENT["LiveTMSClient / MockTMSClient\n(Per-Key Bucket + Backoff + Jitter)"]
    DB[("PostgreSQL (Neon)\n+ Alembic 0001-0004")]

    TMS --> HOOK --> API
    EVAL --> API
    CHAT --> API
    OPS --> API
    HARNESS --> API
    API --> ENG --> GUARD --> PII --> LLM
    ENG --> ACT --> CLIENT --> TMS
    API --> DB
    ACT --> DB
```

## Core Components

1. **API Layer (`app/api/`):**
   - **Mandatory Eval Hooks:** `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages` (`ENABLE_EVAL_ENDPOINTS=true`). Uses direct 1-request `GET /v1/ndr?awb={awb}` lookup on `LiveTMSClient` and stores tenant keys **encrypted per conversation** (`Fernet`) in PostgreSQL so serverless horizontal scaling never crosses or loses tenant credentials.
   - **Customer Web Chat (`app/api/v1/chat.py`):** Masked WhatsApp-style customer channel with per-IP rate limiting and max-turn caps.
   - **Automation (`app/api/v1/automation.py`):** Signed webhook (`X-Webhook-Secret`), scheduled auto-intake poller, and delayed single-reminder escalation worker (`X-Cron-Secret` or `OPERATOR`/`ADMIN` JWT).
   - **Operations Console & RBAC (`app/api/v1/`):** `VIEWER`, `OPERATOR`, and `ADMIN` roles; audited raw PII reveal (`PII_VIEWED` timeline event); persistent human takeover pausing AI automation.
   - **AI Eval Harness (`app/api/v1/eval_harness.py`):** Live runnable held-out paraphrase suite (`n=20`), deterministic safety red-team checks (`n=7`), offline `n=300` gold benchmark snapshot, and verified live sandbox write-back proof.

2. **Conversation Engine (`app/services/conversation_engine.py`):**
   - Deterministic persisted state machine (`INIT` → `GREETED` → `COLLECTING_INFO` → `AWAITING_CONFIRMATION` → `RESOLVED` / `ESCALATED` / `OPTED_OUT` / `HUMAN_TAKEOVER`).
   - Distinct openings for all 5 NDR reason codes (`CUSTOMER_NOT_REACHABLE`, `ADDRESS_ISSUE`, `FUTURE_DELIVERY_REQUESTED`, `CUSTOMER_REFUSED`, `COD_NOT_READY`) in **English, Hindi (Devanagari), Hinglish, and Tamil script**.
   - Pre-LLM opt-out detection (blocks `"STOP"`, `"please stop"`, `"Don't call or text me again"` with zero LLM calls while protecting location phrases like `"I was at the bus stop, send tomorrow morning"`).
   - Weekday, calendar date, and clock-hour parsing (`"Thursday evening"`, `"24th December morning"`, `"tomorrow after 5"`, `"kal shyam ko bhej dena bhai"`) validated deterministically in code (`0..3` days IST, no Sundays).
   - Per-brand `tone`, `allowed_actions`, `allowed_languages`, `max_reminders`, and `no_sunday_delivery` enforced server-side.
   - Post-resolution follow-up guard (`POST_RESOLVED_FOLLOWUP`) prevents restarting slot collection after an outcome is recorded.

3. **LLM Abstraction (`app/integrations/llm/`):**
   - `GeminiLLMProvider` (`gemini-3.8-flash`): `x-goog-api-key` header auth (never logged in URLs), strict JSON `responseSchema`, today's IST date in prompt, PII scrub immediately before leaving the process, bounded retry with jitter on `429`/`5xx`/timeout, and safe deterministic fallback (`MockLLMProvider`) so LLM outages never produce HTTP `500`s.

4. **Resilient TMS Integration (`app/integrations/tms/` & `app/services/tms_action_service.py`):**
   - **`LiveTMSClient` (`app/integrations/tms/live_client.py`):** Bearer auth against `https://d2fx6o52qv8n2b.cloudfront.net`, direct `?awb=` lookup, real `GET /v1/pincodes/{pincode}` serviceability check, `Idempotency-Key` on all 5 writes, and read-only `GET /v1/shipments/{awb}` reconciliation on lost responses (`502`/`504`/timeout).
   - **Per-API-key rate limiter (`KeyedTokenBucketRateLimiter`):** Independent `<= 25 req/min` token bucket keyed by SHA-256 hash of each API key (below the 30/min sandbox limit).
   - **Durable action lifecycle:** Every mutation persists `TMSAction(PENDING, idempotency_key)` before issuing HTTP requests. Because the live sandbox allows overwriting `reattempt` with a *different* `Idempotency-Key`, `TMSActionService` enforces single-reschedule protection locally in PostgreSQL and reconciles ambiguous `UNKNOWN` outcomes before retrying.

5. **Security & Data Privacy (`app/security/`):**
   - Recursive PII redaction before prompts, logs, timeline events, and non-ADMIN API reads (`app/security/pii.py`).
   - Fernet authenticated encryption for per-conversation eval TMS keys (`app/security/crypto.py`).
   - Production startup guard refuses to boot with default or weak `APP_SECRET_KEY` (`< 32` chars).
   - Raw challenge dataset (`data/raw/`) and local secrets remain excluded from Git; fresh clones pass CI using 120 synthetic fallback events in `mock_tms/store.py`.

## Database Schema (Alembic `20261221_0001`–`20261221_0004`)

9 tables on Neon PostgreSQL: `brand_configurations`, `shipments`, `ndr_events`, `conversations` (incl. `tms_api_key_encrypted`), `messages` (`content_redacted`), `tms_actions` (`PENDING`/`CONFIRMED`/`FAILED`/`UNKNOWN` + unique `idempotency_key`), `shipment_timeline_events`, `ops_users`.

## Trade-offs & Week-1 Rollout Metrics

- **Modular monolith over microservices:** Single FastAPI service avoids distributed-transaction complexity while keeping strict protocol boundaries (`TMSClient`, `LLMProvider`).
- **In-process rate limiter:** `KeyedTokenBucketRateLimiter` isolates keys per worker; horizontal multi-replica scale-out should move buckets to Redis/Upstash.
- **Week-1 production metrics:** Contact rate, engagement rate, verified rescue rate (`TMS-CONFIRMED / total NDRs`), RTO rate delta vs baseline, p95 time-to-resolve, duplicate/wrong-reschedule rate (target `0`), opt-out latency & compliance (`100%`), `UNKNOWN` reconciliation rate, and actual billed `₹` per verified rescued shipment.
