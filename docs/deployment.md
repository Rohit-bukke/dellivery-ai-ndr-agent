# Deployment & Verification Guide

## 1. Deployment Status (Honest)

- **Live Frontend (Vercel):** https://dellivery-ndr-frontend.vercel.app
- **Live Backend API (Vercel):** https://dellivery-ai-ndr-agent.vercel.app (`/docs`, `/health`, `/ready`)
- **Database (Neon PostgreSQL):** Managed PostgreSQL (`production` branch, PostgreSQL 18.7) — migrated through **`20261221_0004 (head)`**.
- **TMS Integration Mode:** **`LiveTMSClient` implemented and verified end-to-end** against `https://d2fx6o52qv8n2b.cloudfront.net` (tenant `tc50b039f`, `DLVSC56A5FF6` → `REATTEMPT_SCHEDULED` `2026-12-26 evening`; see [tms-sandbox.md](tms-sandbox.md)). Set `TMS_MODE=live` and `TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net` in Vercel env vars to switch the hosted deployment from mock to live sandbox mode.
- **LLM Provider Status:** `GeminiLLMProvider` is upgraded to `gemini-3.8-flash` (header auth, strict JSON `responseSchema`, today's IST date, retries + safe deterministic fallback). Live calls to `generativelanguage.googleapis.com` with the VM's `GEMINI_API_KEY` returned `HTTP 400 API_KEY_INVALID` (`starts_with_AIza: False`), so live Gemini evaluation must be run with a valid `AIza...` key configured directly in the host environment.

Both the **backend** (`Dockerfile`) and **frontend** (`frontend/Dockerfile` + `frontend/nginx.conf`) remain containerized for independent or unified deployment.

## 2. Required Production Environment Variables

In addition to `.env.production.example`, configure:

- `APP_ENV=production`
- `APP_SECRET_KEY` — **mandatory >= 32-char random secret.** The app refuses to start in production with placeholder or weak values.
- `TMS_KEY_ENCRYPTION_KEY` — optional dedicated Fernet encryption secret for `conversations.tms_api_key_encrypted` (defaults to `APP_SECRET_KEY`).
- `DATABASE_URL` — PostgreSQL connection string (`postgresql+psycopg://...`).
- `CORS_ALLOWED_ORIGINS=https://dellivery-ndr-frontend.vercel.app`
- `ENABLE_EVAL_ENDPOINTS=true`
- `TMS_MODE=live` and `TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net` *(keep `mock` only for local offline tests)*
- `LLM_PROVIDER=gemini` *(or `auto` / `mock`)*, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.8-flash`, `GEMINI_MAX_RETRIES=2`
- `AUTO_INTAKE_ENABLED=false` *(set `true` on scheduled worker / cron once live TMS is connected)*
- `REMINDER_DELAY_MINUTES=120`
- `WEBHOOK_SECRET` — shared secret expected in `X-Webhook-Secret` for `POST /api/v1/webhooks/ndr`
- `CRON_SECRET` — shared secret expected in `X-Cron-Secret` for `POST /api/v1/workers/auto-intake` and `POST /api/v1/workers/reminders`
- `CHAT_MAX_TURNS=12`, `CHAT_RATE_LIMIT_PER_MINUTE=20`

## 3. Running Background Workers (Auto-Intake & Single Reminder)

Run periodically via cron, Cloud Scheduler, Render Cron, or Vercel Cron:

```bash
# CLI option
python -m app.cli run-workers

# HTTP cron option
curl -X POST https://dellivery-ai-ndr-agent.vercel.app/api/v1/workers/reminders \
  -H "X-Cron-Secret: $CRON_SECRET"
curl -X POST https://dellivery-ai-ndr-agent.vercel.app/api/v1/workers/auto-intake \
  -H "X-Cron-Secret: $CRON_SECRET"
```

## 4. Option A — Unified Stack via Docker Compose

1. Copy `.env.example` to `.env` and replace every `CHANGE_ME` placeholder.
2. Build and start:
   ```bash
   docker compose up --build -d
   ```
3. Bootstrap the initial admin account:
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

## 5. Option B — Independent Backend & Frontend Hosting

- **Backend:** Deploy root FastAPI app (`Dockerfile` or Vercel FastAPI preset), apply `alembic upgrade head`, and set all env vars from Section 2.
- **Frontend:** Build `frontend/` with `VITE_API_BASE_URL=https://<backend-domain>` and `npm run build` (output `frontend/dist/`), OR deploy `frontend/Dockerfile`.

## 6. Verification Walkthrough

1. Sign in to `https://dellivery-ndr-frontend.vercel.app` using the Demo Verification `OPERATOR` credentials from `README.md`.
2. Inspect the live KPI strip (`MOCK TMS` badge, `Auto: ON (10s)` refresh toggle) and queue filters.
3. Click **Customer Chat** (topbar or inside any shipment detail panel) to open the WhatsApp-style customer web chat (`/?view=chat&awb=...`) and test multilingual messages (`en`, `hi`, `hinglish`, `ta`) and `STOP` opt-out.
4. Click **Take Over Conversation** in the Ops Console → verify AI replies pause and human replies appear live inside the customer web chat (5s auto-refresh).
5. Test mandatory eval endpoints (`POST /api/eval/conversations` + `POST /api/eval/conversations/{id}/messages`).

## 7. Honest Remaining Blockers & Limitations

1. **Real TMS sandbox docs unreachable:** `https://d1koyi9gmfyw6w.cloudfront.net/` does not resolve in this VM; `LiveTMSClient` and live sandbox pincode/demo records remain blocked until docs are pasted.
2. **Gemini live key validation:** Saved `GEMINI_API_KEY` in the build VM returned `HTTP 400 API_KEY_INVALID`; live Gemini eval and ₹/rescue billing numbers must be measured with a valid `AIza...` key.
3. **Twilio outbound voice (bonus):** Not implemented — no `TWILIO_*` credentials configured.
4. **Rate limiter scaling:** `KeyedTokenBucketRateLimiter` isolates tenants per API key hash within a single worker; move to Redis/Upstash for multi-instance strict global 30 req/min guarantees (eval `tms_api_key` itself is now encrypted in PostgreSQL per conversation!).
5. **Production PII encryption:** Contact fields in `shipments` remain masked in APIs/logs/prompts; column-level encryption at rest for `shipments` is recommended for regulated production use.
