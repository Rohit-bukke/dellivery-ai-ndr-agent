"""Authenticated symmetric encryption for sensitive per-conversation runtime keys."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


def _derive_fernet_key(secret: str) -> bytes:
    """Derive a deterministic 32-byte URL-safe base64 Fernet key with domain separation."""
    digest = hashlib.sha256(f"dellivery-ndr:tms-api-key-v1:{secret}".encode()).digest()
    return base64.urlsafe_b64encode(digest)


def hash_api_key(api_key: str) -> str:
    """Return non-reversible SHA-256 hex digest for keying caches and rate limiters."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:32]


def encrypt_secret(plaintext: str, *, master_secret: str) -> str:
    """Encrypt plaintext using Fernet (AES-128-CBC + HMAC-SHA256)."""
    if not plaintext:
        return ""
    if not master_secret:
        raise ValueError("Encryption secret must be non-empty.")
    fernet = Fernet(_derive_fernet_key(master_secret))
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str, *, master_secret: str) -> str:
    """Decrypt Fernet ciphertext; raises ValueError on wrong key or tampering."""
    if not ciphertext:
        return ""
    if not master_secret:
        raise ValueError("Encryption secret must be non-empty.")
    fernet = Fernet(_derive_fernet_key(master_secret))
    try:
        return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Failed to decrypt stored credential.") from exc
