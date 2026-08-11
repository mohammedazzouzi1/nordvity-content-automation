"""Tests for app/core/crypto.py."""
import pytest

from app.core.config import get_settings
from app.core.crypto import CredentialsEncryptionError, decrypt_secret, encrypt_secret, reset_cache_for_tests


def test_encrypt_then_decrypt_roundtrips():
    plaintext = "super-secret-access-token"
    ciphertext = encrypt_secret(plaintext)

    assert ciphertext != plaintext
    assert decrypt_secret(ciphertext) == plaintext


def test_ciphertext_is_not_plaintext_substring():
    plaintext = "super-secret-access-token"
    ciphertext = encrypt_secret(plaintext)
    assert plaintext not in ciphertext


def test_decrypt_tampered_ciphertext_raises(monkeypatch):
    ciphertext = encrypt_secret("a-token")
    tampered = ciphertext[:-4] + ("A" if ciphertext[-4] != "A" else "B") + ciphertext[-3:]

    with pytest.raises(CredentialsEncryptionError):
        decrypt_secret(tampered)


def test_missing_key_raises_on_encrypt(monkeypatch):
    monkeypatch.delenv("CREDENTIALS_ENCRYPTION_KEY", raising=False)
    get_settings.cache_clear()
    reset_cache_for_tests()
    try:
        with pytest.raises(CredentialsEncryptionError, match="not configured"):
            encrypt_secret("a-token")
    finally:
        get_settings.cache_clear()
        reset_cache_for_tests()


def test_invalid_key_raises(monkeypatch):
    monkeypatch.setenv("CREDENTIALS_ENCRYPTION_KEY", "not-a-valid-fernet-key")
    get_settings.cache_clear()
    reset_cache_for_tests()
    try:
        with pytest.raises(CredentialsEncryptionError, match="not a valid Fernet key"):
            encrypt_secret("a-token")
    finally:
        get_settings.cache_clear()
        reset_cache_for_tests()
