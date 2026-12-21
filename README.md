# Dellivery AI NDR Agent

AI-powered Non-Delivery Report (NDR) resolution backend, resilient TMS integration layer, mandatory evaluation API, and Gurugram operations console.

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

## Key Limitations (Honest Disclosure)

1. Live TMS sandbox docs (`https://d1koyi9gmfyw6w.cloudfront.net/`) were unreachable from the build environment; live TMS adapter is intentionally unimplemented (`TMS_MODE=mock`).
2. `GEMINI_API_KEY` was not configured in the build environment; evaluation ran on the deterministic offline `MockLLMProvider` (`INR 0.0000` measured cost).
3. No external cloud hosting deployment has been executed from this VM — Docker Compose and independent container Dockerfiles are ready for deployment once cloud credentials and live TMS access are provided.
