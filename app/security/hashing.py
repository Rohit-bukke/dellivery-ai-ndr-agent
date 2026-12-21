"""Deterministic hashing helpers for idempotency keys and payload fingerprints."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json(payload: dict[str, Any]) -> str:
    """Serialize a dictionary deterministically for hashing."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def compute_payload_hash(payload: dict[str, Any]) -> str:
    """Return the SHA-256 hex digest of a canonical JSON representation."""
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def build_idempotency_key(
    ndr_id: str,
    action_type: str,
    payload: dict[str, Any],
    *,
    prefix: str = "idem",
) -> str:
    """Derive a deterministic idempotency key for a TMS mutation intent."""
    payload_hash = compute_payload_hash(payload)
    raw = f"{ndr_id}:{action_type}:{payload_hash}".encode()
    digest = hashlib.sha256(raw).hexdigest()[:32]
    return f"{prefix}_{action_type.lower()}_{digest}"


def hash_pii_identifier(value: str) -> str:
    """Return a non-reversible SHA-256 digest for indexing PII like phone numbers."""
    normalized = "".join(ch for ch in value if ch.isdigit()) or value.strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
