"""Encryption at rest for credentials read from the shared users table.

Mirror of backend/app/crypto.py (same `enc:v1:` Fernet format and TOKEN_ENCRYPTION_KEY);
keep the two in sync. Plain values from before encryption shipped are read as-is."""
from functools import lru_cache
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.config import settings

PREFIX = "enc:v1:"


@lru_cache(maxsize=1)
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in (settings.TOKEN_ENCRYPTION_KEY or "").split(",") if k.strip()]
    if not keys:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set")
    return MultiFernet([Fernet(k) for k in keys])


def encrypt_secret(value: Optional[str]) -> Optional[str]:
    if value is None or value.startswith(PREFIX):
        return value
    return PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: Optional[str]) -> Optional[str]:
    """Plain value, or None when no configured key opens it (treated as not connected)."""
    if value is None or not value.startswith(PREFIX):
        return value
    try:
        return _fernet().decrypt(value[len(PREFIX):].encode()).decode()
    except InvalidToken:
        return None
