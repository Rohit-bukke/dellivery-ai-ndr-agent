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


def main() -> None:
    parser = argparse.ArgumentParser(description="Dellivery AI NDR Agent CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-ops-user", help="Create an operations console user from env vars")
    sub.add_parser(
        "seed-demo",
        help="Idempotently seed judge@dellivery.demo (OPERATOR) and synthetic demo records",
    )
    args = parser.parse_args()
    if args.command == "seed-ops-user":
        raise SystemExit(seed_ops_user())
    if args.command == "seed-demo":
        from app.demo_seed import run_cli_seed_demo

        raise SystemExit(run_cli_seed_demo())


if __name__ == "__main__":
    main()
