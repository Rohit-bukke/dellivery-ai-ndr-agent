# Database Design — Dellivery AI NDR Agent (Phase 2)

## 1. Engine & Migration Strategy

- **Target database:** PostgreSQL 16 (configured via `DATABASE_URL=postgresql+psycopg://...`).
- **ORM:** SQLAlchemy 2.x Declarative with `Uuid(as_uuid=True)` and `JSON().with_variant(JSONB(), "postgresql")`.
- **Cross-dialect testing:** Schema and constraints are compatible with both PostgreSQL and SQLite (`PRAGMA foreign_keys=ON` enabled on SQLite connections).
- **Migrations:** Alembic (`alembic.ini`, `alembic/env.py`, `alembic/versions/20261221_0001_initial_schema.py`). All 7 tables, foreign keys, unique constraints, check constraints, and composite indexes are created cleanly in `upgrade()` and removed in `downgrade()`.

---

## 2. Entity-Relationship Overview

```mermaid
erDiagram
    brand_configurations ||--o{ shipments : configures
    shipments ||--o{ ndr_events : records
    shipments ||--o{ conversations : has
    ndr_events ||--o{ conversations : opens
    conversations ||--o{ messages : contains
    shipments ||--o{ tms_actions : mutates
    ndr_events ||--o{ tms_actions : triggers
    conversations ||--o{ tms_actions : initiates
    shipments ||--o{ shipment_timeline_events : logs
    ndr_events ||--o{ shipment_timeline_events : references
    tms_actions ||--o{ shipment_timeline_events : references
```

---

## 3. Tables & Constraints

### 3.1 `brand_configurations`
Per-brand policy knobs and guardrails.
- **PK:** `id` (UUID)
- **Unique / Indexed:** `brand_name`, `slug`
- **Key Columns:** `is_active`, `default_language`, `allow_prepaid_switch`, `allow_discounts` (default `false`), `allow_refund_promises` (default `false`), `max_reattempt_days` (default `3`), `no_sunday_delivery` (default `true`), `allowed_slots` (JSONB), `max_reminders` (default `1`), `cost_alert_threshold_inr` (default `10.00`), `metadata_json`, `created_at`, `updated_at`
- **Check Constraints:**
  - `ck_brand_max_reattempt_days`: `1..3`
  - `ck_brand_max_reminders`: `0..3`
  - `ck_brand_cost_threshold_nonneg`: `>= 0`

### 3.2 `shipments`
Canonical shipment record keyed by `awb`.
- **PK:** `id` (UUID)
- **Unique / Indexed:** `awb` (unique), `brand_id`, `current_status`, `customer_phone_hash`, `opted_out`, `address_city`, `address_pincode`, `latest_ndr_at`
- **Composite Indexes:** `(brand_id, current_status)`, `(opted_out, current_status)`
- **FK:** `brand_id → brand_configurations.id` (`ON DELETE RESTRICT`)
- **Check Constraints:**
  - `ck_shipment_cod_amount_nonneg`: `cod_amount >= 0`
  - `ck_shipment_attempt_count_nonneg`: `attempt_count >= 0`
  - `ck_shipment_payment_mode`: `'COD' | 'PREPAID'`
  - `ck_shipment_status`: `'NDR_OPEN' | 'REATTEMPT_SCHEDULED' | 'ADDRESS_UPDATED' | 'PREPAID_LINK_SENT' | 'RTO_MARKED' | 'OPTED_OUT' | 'ESCALATED'`
- **PII Columns:** `customer_name`, `customer_phone`, `address_line1`, `address_landmark` (stored operationally for courier/channel needs, excluded from API read DTOs and logs). `customer_phone_hash` allows deterministic indexing without logging raw numbers.

### 3.3 `ndr_events`
Each failed delivery attempt ingested from the TMS feed.
- **PK:** `id` (UUID)
- **Unique / Indexed:** `ndr_id` (unique), `shipment_id`, `reason_code`, `attempted_at`, `processing_status`
- **Composite Indexes:** `(processing_status, attempted_at)`, `(shipment_id, attempt_no)`
- **FK:** `shipment_id → shipments.id` (`ON DELETE CASCADE`)
- **Key Columns:** `courier_remark`, `attempt_no`, `ingestion_source` (`POLL`/`WEBHOOK`/`MANUAL`), `processing_status` (`NEW`/`IN_PROGRESS`/`RESOLVED`/`ESCALATED`/`OPTED_OUT`), `raw_payload_redacted` (JSONB)
- **Check Constraints:** `attempt_no >= 1`, valid `reason_code` (exact 5 codes from dataset), valid `processing_status`, valid `ingestion_source`.

### 3.4 `conversations`
Customer outreach thread per `(ndr_event_id, channel)`.
- **PK:** `id` (UUID)
- **Unique Constraint:** `uq_conversations_ndr_channel` (`ndr_event_id`, `channel`)
- **Composite Index:** `(status, updated_at)`
- **FKs:** `shipment_id → shipments.id` (`CASCADE`), `ndr_event_id → ndr_events.id` (`CASCADE`)
- **Key Columns:** `channel` (`WHATSAPP`/`SMS`/`WEB`/`VOICE`), `status` (`OPEN`/`WAITING_CUSTOMER`/`REMINDER_SENT`/`HUMAN_TAKEOVER`/`RESOLVED`/`OPTED_OUT`/`CLOSED`), `detected_language`, `reminder_count`, `taken_over_by`, `taken_over_at`, `total_cost_inr` (`Numeric(10,4)`), `resolved_outcome`, `last_customer_message_at`, `closed_at`
- **Check Constraints:** `reminder_count >= 0`, `total_cost_inr >= 0`, valid `channel`, valid `status`.

### 3.5 `messages`
Individual turns inside a conversation (redacted at write time).
- **PK:** `id` (UUID)
- **Unique Constraint:** `uq_messages_external_message_id` (`external_message_id`)
- **Composite Index:** `(conversation_id, sent_at)`
- **FK:** `conversation_id → conversations.id` (`CASCADE`)
- **Key Columns:** `direction` (`INBOUND`/`OUTBOUND`/`SYSTEM`), `sender_type` (`CUSTOMER`/`AI_AGENT`/`HUMAN_AGENT`/`SYSTEM`), `content_redacted`, `detected_language`, `token_count`, `cost_inr`, `metadata_json`, `sent_at`
- **Check Constraints:** `token_count >= 0`, `cost_inr >= 0`, valid `direction`, valid `sender_type`.

### 3.6 `tms_actions`
Durable ledger of outbound TMS mutations and reconciliation state.
- **PK:** `id` (UUID)
- **Unique / Indexed:** `idempotency_key` (unique, NOT NULL), `shipment_id`, `ndr_event_id`, `conversation_id`, `action_type`, `state`, `external_action_id`
- **Composite Indexes:** `(state, next_retry_at)`, `(shipment_id, action_type, state)`
- **FKs:** `shipment_id → shipments.id` (`CASCADE`), `ndr_event_id → ndr_events.id` (`CASCADE`), `conversation_id → conversations.id` (`SET NULL`)
- **Key Columns:** `payload_hash` (SHA-256), `request_payload_redacted` (JSONB), `response_payload_redacted` (JSONB nullable), `attempt_count`, `last_http_status`, `error_code`, `error_message`, `next_retry_at`, `reconciled_at`, `confirmed_at`
- **Check Constraints:**
  - `ck_tms_action_type`: `'REATTEMPT' | 'ADDRESS_UPDATE' | 'PREPAID_LINK' | 'MARK_RTO' | 'OPT_OUT'`
  - `ck_tms_action_state`: `'PENDING' | 'CONFIRMED' | 'FAILED' | 'UNKNOWN'`
  - `ck_tms_action_attempt_count_nonneg`: `attempt_count >= 0`

### 3.7 `shipment_timeline_events`
Append-only audit log for shipment lifecycle inspection.
- **PK:** `id` (UUID)
- **Indexed:** `shipment_id`, `ndr_event_id`, `tms_action_id`, `event_type`, `occurred_at`
- **Composite Index:** `(shipment_id, occurred_at)`
- **FKs:** `shipment_id → shipments.id` (`CASCADE`), `ndr_event_id → ndr_events.id` (`SET NULL`), `tms_action_id → tms_actions.id` (`SET NULL`)
- **Key Columns:** `actor` (`SYSTEM`/`TMS`/`CUSTOMER`/`HUMAN_AGENT`/`AI_AGENT`), `summary` (redacted), `details_json` (redacted), `occurred_at`, `created_at`.

---

## 4. Known Design Trade-offs

- **Operational PII in `shipments`:** Stored unencrypted in Phase 2 so future messaging/TMS workflows can read delivery fields. Production deployment should enable PostgreSQL disk encryption plus application-layer envelope encryption.
- **Single-key-per-action `tms_actions`:** Retrying a reconciled-absent `FAILED` action reuses the existing row and `idempotency_key` (`attempt_count` increments). Per-attempt HTTP trace history is recorded in `shipment_timeline_events`.
