"""CLI helpers for bootstrapping operations users without hardcoded credentials."""

from __future__ import annotations

import argparse
import os
import sys

from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.ops_user import OpsUser
from app.security.auth import hash_password


def seed_ops_user() -> int:
    email = os.getenv("OPS_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("OPS_ADMIN_PASSWORD", "")
    full_name = os.getenv("OPS_ADMIN_NAME", "Operations Admin").strip()
    role = os.getenv("OPS_ADMIN_ROLE", "ADMIN").strip().upper()

    if not email or not password:
        print("Error: OPS_ADMIN_EMAIL and OPS_ADMIN_PASSWORD must be set in environment.", file=sys.stderr)
        return 1
    if role not in ("VIEWER", "OPERATOR", "ADMIN"):
        print(f"Error: invalid OPS_ADMIN_ROLE '{role}'.", file=sys.stderr)
        return 1

    factory = get_session_factory()
    with factory() as session:
        existing = session.scalar(select(OpsUser).where(OpsUser.email == email))
        if existing is not None:
            print(f"Ops user '{email}' already exists (role={existing.role}).")
            return 0
        user = OpsUser(
            email=email,
            full_name=full_name,
            role=role,
            password_hash=hash_password(password),
            is_active=True,
        )
        session.add(user)
        session.commit()
        print(f"Created ops user '{email}' with role={role}.")
    return 0


def run_workers() -> int:
    from app.api.deps import build_tms_client_for_key
    from app.core.config import get_settings
    from app.integrations.llm import build_llm_provider
    from app.services.automation_service import run_auto_intake, run_due_reminders
    from app.services.tms_action_service import TMSActionService

    settings = get_settings()
    settings.validate_runtime_security()
    llm = build_llm_provider(settings)
    factory = get_session_factory()
    with factory() as session:
        tms_client = build_tms_client_for_key(settings, settings.tms_api_key)
        try:
            action_svc = TMSActionService(session, tms_client, timezone=settings.timezone)
            if settings.auto_intake_enabled:
                intake = run_auto_intake(
                    session,
                    tms_client,
                    llm,
                    action_service=action_svc,
                    timezone=settings.timezone,
                    page_size=settings.tms_page_size,
                )
                print(
                    f"auto-intake: created={intake.events_created} started={intake.conversations_started} "
                    f"opted_out_skipped={intake.skipped_opted_out} errors={len(intake.errors)}"
                )
            rem = run_due_reminders(
                session,
                llm,
                action_service=action_svc,
                timezone=settings.timezone,
                delay_minutes=settings.reminder_delay_minutes,
            )
            print(
                f"reminders: checked={rem.checked} sent={rem.reminders_sent} "
                f"escalated={rem.escalated_no_reply} errors={len(rem.errors)}"
            )
        finally:
            tms_client.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Dellivery AI NDR Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-ops-user", help="Create an operations console user from env vars")
    sub.add_parser(
        "seed-demo",
        help="Idempotently seed judge@dellivery.demo (OPERATOR) and synthetic demo records",
    )
    sub.add_parser(
        "run-workers",
        help="Run automatic NDR intake (if AUTO_INTAKE_ENABLED=true) and single-reminder worker",
    )
    args = parser.parse_args()
    if args.command == "seed-ops-user":
        raise SystemExit(seed_ops_user())
    if args.command == "seed-demo":
        from app.demo_seed import run_cli_seed_demo

        raise SystemExit(run_cli_seed_demo())
    if args.command == "run-workers":
        raise SystemExit(run_workers())


if __name__ == "__main__":
    main()
