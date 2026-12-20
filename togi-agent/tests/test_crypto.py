"""Agent reads the backend's encrypted credentials (same format, same key)."""
import base64

from cryptography.fernet import Fernet

from app import crypto


def test_reads_backend_format():
    key = base64.urlsafe_b64encode(b"test-key-for-pytest-only-32bytes")
    stored = "enc:v1:" + Fernet(key).encrypt(b"1//refresh").decode()  # what the backend writes
    assert crypto.decrypt_secret(stored) == "1//refresh"


def test_roundtrip_and_legacy_plain():
    assert crypto.decrypt_secret(crypto.encrypt_secret("ya29.x")) == "ya29.x"
    assert crypto.decrypt_secret("legacy-plain") == "legacy-plain"
    assert crypto.encrypt_secret(None) is None
