"""Symmetric encryption for secrets that must be persisted (OAuth access/
refresh tokens -- see app/models/social_account.py) but must never be
stored in plaintext in the database.

Uses Fernet (AES-128-CBC + HMAC, from the `cryptography` package's
high-level recipe layer) rather than hand-rolled AES: it's authenticated
(tamper-evident, not just confidential) and handles IV generation/key
rotation-friendly framing itself. A single symmetric key
(`settings.credentials_encryption_key`) encrypts everything -- this is a
single-deployment app with one database, not a multi-tenant SaaS needing
per-tenant key isolation, so per-token or per-partner keys would be
unjustified complexity for the actual threat model (an attacker with
read access to the database, not to the app server's environment).

Deliberately fails closed: encrypting/decrypting without a configured key
raises rather than silently falling back to plaintext storage, since a
stored token is worthless security theater if it can't actually be
decrypted -- or worse, was silently stored in plaintext.
"""
from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class CredentialsEncryptionError(Exception):
    """Raised when a secret cannot be encrypted or decrypted -- a missing/
    invalid CREDENTIALS_ENCRYPTION_KEY, or a ciphertext that fails
    authentication (tampered, corrupted, or encrypted under a different
    key)."""


@lru_cache
def _fernet() -> Fernet:
    key = get_settings().credentials_encryption_key
    if not key:
        raise CredentialsEncryptionError(
            "CREDENTIALS_ENCRYPTION_KEY is not configured -- cannot encrypt or "
            "decrypt stored OAuth credentials. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; "
            'print(Fernet.generate_key().decode())"'
        )
    try:
        return Fernet(key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise CredentialsEncryptionError(
            "CREDENTIALS_ENCRYPTION_KEY is not a valid Fernet key."
        ) from exc


def encrypt_secret(plaintext: str) -> str:
    """Returns an opaque, base64-encoded ciphertext safe to persist."""
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    """Reverses encrypt_secret. Raises CredentialsEncryptionError if the
    ciphertext doesn't authenticate (wrong key, corrupted/tampered data)."""
    try:
        return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise CredentialsEncryptionError(
            "Stored credential could not be decrypted -- wrong "
            "CREDENTIALS_ENCRYPTION_KEY, or the data is corrupted/tampered."
        ) from exc


def reset_cache_for_tests() -> None:
    """Test-only: clears the cached Fernet instance so a test can swap
    CREDENTIALS_ENCRYPTION_KEY via monkeypatch + get_settings.cache_clear()
    and have it actually take effect."""
    _fernet.cache_clear()
