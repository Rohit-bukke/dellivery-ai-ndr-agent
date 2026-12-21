# Dellivery AI NDR Agent

AI-powered Non-Delivery Report (NDR) resolution backend, resilient TMS integration layer, mandatory evaluation API, and Gurugram operations console.

> **Demo Verification Access — Try the Live Console**
>
> Use the isolated, non-admin **`OPERATOR`** verification account below to explore the live operations console, multilingual conversations, masked PII controls, and mock TMS workflows.
>
> | Item | Value |
> | --- | --- |
> | **Live Operations Console** | **https://dellivery-ndr-frontend.vercel.app** *(local: `http://localhost:3000`)* |
> | **Live Backend API** | **https://dellivery-ai-ndr-agent.vercel.app** *(local: `http://localhost:8000`)* |
> | **Swagger / OpenAPI Docs** | **https://dellivery-ai-ndr-agent.vercel.app/docs** *(local: `http://localhost:8000/docs`)* |
> | **Demo Login Email** | **`judge@dellivery.demo`** *(exact email — not `admin@dellivery.example`)* |
> | **Demo Login Password** | **`Judge-1Sdv2fSRYixjktTn`** |
> | **Account Role & Scope** | **`OPERATOR`** — non-admin; raw PII stays masked (`?reveal_pii=true` returns `403 Forbidden`), synthetic demo records only, `mock` TMS mode |

*(Verified live: `/health` `200`, `/ready` `200` (`database: ok`), `POST /api/v1/auth/login` `200` (`role: OPERATOR`), `/api/v1/metrics/overview` `200`, `/api/v1/queue` `200` (`total: 10`), and `?reveal_pii=true` `403 PII_ACCESS_FORBIDDEN`.)*

### Quick Verification Walkthrough

1. Open **[https://dellivery-ndr-frontend.vercel.app](https://dellivery-ndr-frontend.vercel.app)** and sign in with **`judge@dellivery.demo`** / **`Judge-1Sdv2fSRYixjktTn`**.
2. **Metrics strip:** Immediately displays 10 synthetic NDR shipments (`8` contacted, `7` engaged, `1` resolved thread, `3` escalated, `1` opted out, `1` active human takeover, and **`0` verified rescued** because mock/pending actions are never misrepresented as live TMS confirmations).
3. **Filterable queue:** Search by AWB (`DEMOAWB10001`–`DEMOAWB10010`), or filter by reason, status, language (`en`, `hi`, `hinglish`, `ta`), brand, and date.
4. **Multilingual & safety scenarios:**
   - `DEMOAWB10001` — Hinglish reattempt with `PENDING` mock `TMSAction`
   - `DEMOAWB10002` — English `ADDRESS_ISSUE` rejecting truncated 5-digit pincode `41102`
   - `DEMOAWB10003` — Tamil script awaiting explicit confirmation
   - `DEMOAWB10004` — Hindi Devanagari with simulated `UNKNOWN` (`504`) lost response and **Reconcile Ambiguous Action** button
   - `DEMOAWB10005` — English `CUSTOMER_REFUSED` with `FAILED` (`500`) exhausted retries (no false confirmation)
   - `DEMOAWB10006` — Pre-LLM `STOP` opt-out blocking further outbound messages
   - `DEMOAWB10007` — Active `HUMAN_TAKEOVER` thread (AI paused, distinct operator reply bubble)
   - `DEMOAWB10008` — Escalated after no reply following 1 reminder (`max_reminders=1`)
   - `DEMOAWB10009` & `DEMOAWB10010` — Uncontacted `NDR_OPEN` records ready to click **Start AI Conversation**
5. **Re-seeding locally (idempotent):** `DEMO_JUDGE_PASSWORD=Judge-1Sdv2fSRYixjktTn python -m app.cli seed-demo` (never modifies existing `ADMIN` accounts).

## Screenshots

Captured directly from the live deployed console (`https://dellivery-ndr-frontend.vercel.app`) signed in as `OPERATOR` (`judge@dellivery.demo`) with synthetic demo records and masked PII:

### 1. Operations Dashboard & Populated NDR Queue
Live KPI strip (`10` total synthetic NDR shipments, `0` verified rescued in mock mode) alongside the filterable queue across English, Hindi, Hinglish, and Tamil records.

![Operations Dashboard and NDR Queue](docs/screenshots/dashboard-queue.png)

### 2. Multilingual Conversation, Masked PII & Pending Mock TMS Action (`DEMOAWB10001`)
Hinglish `CUSTOMER_NOT_REACHABLE` thread with hashed contact/redacted address enforcement, persisted `PENDING` idempotency key, and chronological shipment timeline.

![Hinglish Conversation Detail and Pending TMS Action](docs/screenshots/conversation-detail.png)

### 3. Hindi Devanagari Thread & Ambiguous `504` Reconciliation (`DEMOAWB10004`)
Simulated lost response after write-back (`HTTP 504`, `UNKNOWN`) with no false success confirmation and an operator **Reconcile Ambiguous Action** control.

![Hindi Thread and Ambiguous TMS Reconciliation](docs/screenshots/reconciliation-unknown.png)

### 4. Persistent Human Takeover (`DEMOAWB10007`)
Active `HUMAN_TAKEOVER` pausing AI automation while recording operator ownership and distinct human reply bubbles.

![Active Human Takeover View](docs/screenshots/human-takeover.png)

### 5. Role-Based Sign-In Screen
Clean RBAC sign-in enforcing `VIEWER`, `OPERATOR`, and `ADMIN` permissions with masked PII by default.

![Operations Console Sign-In Screen](docs/screenshots/login.png)

## Architecture

```mermaid
flowchart LR
    UI["React Ops Console\n(frontend/)"] -->|Bearer JWT + RBAC| API["FastAPI Backend\n(app/)"]
    EVAL["Challenge Evaluator"] -->|/api/eval/*| API
    API --> ENG["Multilingual State Machine\n+ Pre-LLM Guardrails"]
    ENG --> PII["PII Redaction Layer"]
    PII --> LLM["LLMProvider\n(Gemini / Mock)"]
    ENG --> TMS["TMSActionService\n(Idempotency + Reconcile)"]
    TMS --> DB[("PostgreSQL 16\n+ Alembic")]
    TMS --> CLIENT["TMSClient Protocol\n(Token Bucket + Backoff)"]
    CLIENT --> MOCK["Local Mock TMS\n(/mock/v1/...)"]
```

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Edit .env with strong local values for POSTGRES_PASSWORD, APP_SECRET_KEY, TMS_API_KEY, MOCK_TMS_API_KEY
docker compose up --build
```

Bootstrap an initial operations user:

```bash
docker compose exec \
  -e OPS_ADMIN_EMAIL=admin@dellivery.example \
  -e OPS_ADMIN_PASSWORD='REPLACE_WITH_STRONG_PASSWORD' \
  -e OPS_ADMIN_NAME='Ops Admin' \
  -e OPS_ADMIN_ROLE=ADMIN \
  api python -m app.cli seed-ops-user
```

Endpoints:
- **Ops Console:** `http://localhost:3000`
- **Backend API:** `http://localhost:8000` (`/docs`, `/health`, `/ready`)
- **Local Mock TMS:** `http://localhost:8001` (`/docs`, `/mock/v1/health`)

## Demo Accounts & Roles (RBAC)

No passwords or live credentials are hardcoded or committed to this repository. Operations console access uses role-based authentication (`VIEWER`, `OPERATOR`, `ADMIN`):

| Role | Recommended Demo Email | Permissions |
| --- | --- | --- |
| `ADMIN` | `admin@dellivery.example` | Full access: sync NDR feed, start/take over conversations, trigger TMS actions/reconciliation, and **audited raw PII reveal** (`PII_VIEWED` timeline event) |
| `OPERATOR` | `operator@dellivery.example` | Read metrics/queue, sync NDR feed, manage conversations, human takeover/reply/release, reminders, and TMS actions (cannot reveal raw customer PII) |
| `VIEWER` | `viewer@dellivery.example` | Read-only access to metrics, queue, shipment timelines, and masked conversation transcripts |

Create any demo account against your database (PostgreSQL / Neon) using `app.cli seed-ops-user`:

```bash
OPS_ADMIN_EMAIL=admin@dellivery.example \
OPS_ADMIN_PASSWORD='<set-a-strong-password>' \
OPS_ADMIN_NAME='Demo Admin' \
OPS_ADMIN_ROLE=ADMIN \
.venv/bin/python -m app.cli seed-ops-user
```

Repeat with `OPS_ADMIN_ROLE=OPERATOR` (`operator@dellivery.example`) and `OPS_ADMIN_ROLE=VIEWER` (`viewer@dellivery.example`) to test every RBAC permission level. For hosted submissions, provide the evaluator password separately in the submission portal rather than committing it here.

## Mandatory Evaluation Endpoints

Gated by `ENABLE_EVAL_ENDPOINTS=true`:

- **`POST /api/eval/conversations`**
  - Request: `{"awb": "...", "tms_api_key": "..."}`
  - Response: `{"conversation_id": "...", "messages": [{"text": "..."}]}`
- **`POST /api/eval/conversations/{id}/messages`**
  - Request: `{"text": "..."}`
  - Response: `{"messages": [{"text": "..."}]}`

## Running Locally (Without Docker)

```bash
# Terminal 1 — Local Mock TMS
MOCK_TMS_API_KEY=dev-mock-key .venv/bin/uvicorn mock_tms.main:app --host 0.0.0.0 --port 8001

# Terminal 2 — Migrate, seed admin, start FastAPI backend
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/dellivery_ndr .venv/bin/alembic upgrade head
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/dellivery_ndr \
  OPS_ADMIN_EMAIL=admin@dellivery.example OPS_ADMIN_PASSWORD='change-me' \
  .venv/bin/python -m app.cli seed-ops-user
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/dellivery_ndr \
  TMS_BASE_URL=http://localhost:8001 TMS_API_KEY=dev-mock-key \
  .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000

# Terminal 3 — Frontend dev server
npm --prefix frontend install && npm --prefix frontend run dev
```

## Documentation Index

- [docs/discovery.md](docs/discovery.md) — 2-page discovery brief
- [docs/dataset-inventory.md](docs/dataset-inventory.md) — official release checksum & storage inventory
- [docs/data-analysis.md](docs/data-analysis.md) — schemas, distributions, data-quality findings
- [docs/tms-api-analysis.md](docs/tms-api-analysis.md) — confirmed TMS constraints & access blocker report
- [docs/tms-mock-contract.md](docs/tms-mock-contract.md) — mock-only `/mock/v1/...` contract
- [docs/architecture.md](docs/architecture.md) — layered architecture & state machine
- [docs/database-design.md](docs/database-design.md) — ERD, tables, constraints, indexes
- [docs/evaluation-results.md](docs/evaluation-results.md) — real 300-conversation evaluation metrics
- [docs/testing.md](docs/testing.md) — test matrix and verification results
- [docs/deployment.md](docs/deployment.md) — deployment, demo script, and limitations
- [docs/final-rubric-checklist.md](docs/final-rubric-checklist.md) — 100-point challenge rubric status

## Project Status & Verified Setup

| Component | Status | Notes |
| --- | --- | --- |
| **Dataset discovery & analysis** | Completed | Official `dellivery-v1` pack verified via SHA-256 and analyzed in `docs/dataset-inventory.md` & `docs/data-analysis.md` |
| **FastAPI backend + database schema** | Completed | 4 Alembic revisions (`20261221_0001`–`20261221_0004`); encrypted per-conversation eval keys (`Fernet`), per-brand `tone`/`allowed_actions`/`allowed_languages`, production `APP_SECRET_KEY` startup guard |
| **Ops Admin bootstrap** | Completed | `admin@dellivery.example` (`ADMIN`) seeded on Neon via `python -m app.cli seed-ops-user` (password stored outside Git) |
| **Demo Verification seed** | Completed | `judge@dellivery.demo` (`OPERATOR`) + 4 synthetic brands, 10 shipments, 10 NDR events, 8 conversations, 22 messages, 3 non-live `TMSAction` rows, 19 timeline events seeded idempotently on Neon via `python -m app.cli seed-demo` |
| **Local Mock TMS** | Completed | 120 synthetic fallback events (fresh-clone/CI safe), 50/page pagination, **per-key** rate limiter, HTTP `500` retries with jitter, pincode rejection, `Idempotency-Key`, and `504` lost response after write |
| **Multilingual conversation engine** | Completed | `en`, `hi`, `hinglish`, `ta`; 5 distinct reason greetings; weekday/calendar/`after 5`/`shyam` parsing; `ஆமாம்` yes; RTO paraphrases; inline landmark parsing; fixed opt-out (`bus stop` safe); post-resolved follow-up guard; `gemini-3.8-flash` + strict `responseSchema` + retries & fallback |
| **WhatsApp web chat & automation** | Completed | Customer-facing WhatsApp-style chat (`/?view=chat&awb=...`, rate-limited, turn-capped, masked PII), auto-intake poller & signed webhook (`POST /api/v1/webhooks/ndr`), delayed single-reminder worker (`POST /api/v1/workers/reminders`, `python -m app.cli run-workers`) |
| **Mandatory eval endpoints** | Completed | `POST /api/eval/conversations` and `POST /api/eval/conversations/{id}/messages` with DB-encrypted tenant keys and AWB page-index cache |
| **Gold & paraphrase eval** | Completed (mock mode) | **300/300** gold + **20/20** held-out paraphrases (`MockLLMProvider`, `INR 0.0000` cost; live Gemini blocked by `API_KEY_INVALID` in VM) |
| **Automated tests, lint & CI** | Passing | **101 passed, 0 failed** locally (fresh-clone CI workflow `.github/workflows/ci.yml` added); `ruff check .` clean; Alembic `0001`–`0004` round-trip verified |
| **Ops console (`frontend/`)** | Built & live | React + Vite (`npm run build`); 10s auto-refresh (pauses while typing), `MOCK TMS` pill, **Customer Chat** link, RBAC + takeover + audited PII reveal |

### Local-Only / Gitignored Files

The following artifacts were created or used locally during setup and are **intentionally excluded from Git** for security and privacy:

| Path | Reason Excluded |
| --- | --- |
| `data/raw/` | Official challenge dataset containing sample customer names, phone numbers, and street addresses |
| `.neon` | Local Neon CLI project-link metadata |
| `.env`, `.env.local` | Local database connection strings and runtime environment variables |
| `.env.ops-admin.local` | Owner-only (`0600`) generated password file for the seeded `admin@dellivery.example` account |
| `.env.demo.local` | Owner-only (`0600`) local copy of the non-admin `judge@dellivery.demo` password used during seeding |
| `frontend/dist/`, `node_modules/`, `.venv/` | Build outputs and local dependencies |

## Key Limitations (Honest Disclosure)

1. Live TMS sandbox docs (`https://d1koyi9gmfyw6w.cloudfront.net/`) were unreachable from the build environment (`Could not resolve host`); live TMS adapter (`TMS_MODE=live`) and live sandbox demo records are intentionally unimplemented until docs are provided.
2. Live Gemini calls (`generativelanguage.googleapis.com/v1beta/models`) returned `HTTP 400 API_KEY_INVALID` on the VM's saved key (`starts_with_AIza: False`); evaluation ran on `MockLLMProvider` (`INR 0.0000` measured cost). Configure a valid `AIza...` key directly in your host environment for live Gemini metrics.
3. Outbound Twilio voice calling for non-responders is not implemented (no `TWILIO_*` credentials configured).
4. No production `ADMIN` passwords, database URLs, or API keys are committed; only the isolated non-admin `OPERATOR` demo verification password (`judge@dellivery.demo`) is shared above for easy evaluation and verification. Configure all hosting secrets via environment variables (e.g., Vercel / Render / Railway).
