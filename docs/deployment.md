# Deployment & Demo Guide

## 1. Deployment Status (Honest)

No external cloud URL is currently live from this environment (no hosting platform credentials connected, and the live TMS sandbox `https://d1koyi9gmfyw6w.cloudfront.net/` was unreachable). Both the **backend** (`Dockerfile`) and **frontend** (`frontend/Dockerfile` + `frontend/nginx.conf`) are containerized for independent or unified deployment.

## 2. Option A — Unified Stack via Docker Compose

1. Copy `.env.example` to `.env` and replace every `CHANGE_ME` placeholder:
   - `POSTGRES_PASSWORD`
   - `APP_SECRET_KEY` (64+ hex characters)
   - `TMS_API_KEY` and `MOCK_TMS_API_KEY`
   - `GEMINI_API_KEY` (optional; leave blank to use `MockLLMProvider`, or set `LLM_PROVIDER=gemini` with a real key)
   - `ENABLE_EVAL_ENDPOINTS=true`
2. Build and start:
   ```bash
   docker compose up --build -d
   ```
3. Bootstrap the first admin account:
   ```bash
   docker compose exec \
     -e OPS_ADMIN_EMAIL=admin@dellivery.example \
     -e OPS_ADMIN_PASSWORD='<strong-password>' \
     -e OPS_ADMIN_NAME='Ops Admin' \
     -e OPS_ADMIN_ROLE=ADMIN \
     api python -m app.cli seed-ops-user
   ```
4. Verify health checks:
   - `GET http://localhost:8000/health` → `{"status":"ok",...}`
   - `GET http://localhost:8000/ready` → `{"status":"ready","database":"ok"}`
   - `GET http://localhost:8001/mock/v1/health` → `{"status":"ok","service":"mock_tms",...}`
   - `GET http://localhost:3000/` → Ops Console HTML

## 3. Option B — Independent Backend & Frontend Hosting

- **Backend (e.g., Cloud Run / Render / Railway / Fly.io):**
  - Build root `Dockerfile`.
  - Provide managed PostgreSQL (`DATABASE_URL=postgresql+psycopg://...`).
  - Run `alembic upgrade head` on startup (or as a release step).
  - Set `CORS_ALLOWED_ORIGINS=https://<frontend-domain>`.
  - Set all values from `.env.production.example`.
- **Frontend (e.g., Cloud Run / Vercel / Netlify / static Nginx):**
  - Build `frontend/` with `VITE_API_BASE_URL=https://<backend-domain>` and `npm run build` (output `frontend/dist/`), OR build `frontend/Dockerfile`.

## 4. 5-Minute Live Demo Flow

1. Sign in to the Operations Console as `ADMIN` or `OPERATOR`.
2. Click **Sync NDR Feed** to ingest 50 NDR events from `mock_tms`.
3. Filter queue by reason (`ADDRESS_ISSUE` or `CUSTOMER_NOT_REACHABLE`) or search an AWB.
4. Click an AWB → **Start AI Conversation** → observe multilingual greeting & `CONVERSATION_STARTED` timeline entry.
5. Call `POST /api/eval/conversations` + `POST /api/eval/conversations/{id}/messages` with a customer reply (`"parso subah theek hai"` → `"Haan sahi hai"`) → refresh detail panel to inspect:
   - `TMSAction` state `CONFIRMED` with persisted `idempotency_key`
   - Full chronological `ShipmentTimelineEvent` history
   - Live KPI cards updating `Verified Rescued` and `Rescue Rate` (explicit denominator)
6. Click **Take Over Conversation** → verify AI pauses and human messages render in distinct operator bubbles → click **Release Back to AI**.
7. Test `ADMIN` vs `OPERATOR` on **Reveal PII (Audited)** and confirm `PII_VIEWED` appears in the timeline.

## 5. Production Readiness Limitations

- Live TMS adapter (`TMS_MODE=live`) cannot be finalized until `https://d1koyi9gmfyw6w.cloudfront.net/` documentation is accessible.
- Rate limiter is in-process (`TokenBucketRateLimiter`); multi-replica production deployments should migrate to Redis or Postgres advisory locks.
- Operational contact fields in `shipments` should add envelope/column-level encryption at rest for production compliance.
- Eval endpoint in-memory `tms_api_key` session map clears on process restart (use Redis/encrypted ephemeral cache for multi-worker deployments).
- `app/api/v1/analytics.py` queue filtering runs Python post-filtering for `reason_code`/`language` across joined shipments — fine for pilot scale (~2,000 events), optimize to pure SQL lateral join / window function for 100k+ scale.
