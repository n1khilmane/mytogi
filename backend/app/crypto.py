"""Encryption at rest for stored third-party credentials (Google OAuth tokens, HubSpot keys).

A database copy (dump, backup, snapshot, or any direct reader such as togi-agent) must not
yield working Gmail/HubSpot credentials without TOKEN_ENCRYPTION_KEY, which lives only in the
service environment. Fernet = AES-128-CBC + HMAC-SHA256. TOKEN_ENCRYPTION_KEY is a
comma-separated list: the first key encrypts, all keys decrypt; scripts/encrypt_credentials.py
--rotate moves everything to the first key. Values stored before encryption shipped (no prefix)
are read as-is until scripts/encrypt_credentials.py (run by deploy.sh) rewrites them.

togi-agent/app/crypto.py mirrors encrypt_secret/decrypt_secret; keep the format in sync."""
from functools import lru_cache
from typing import Optional

import structlog
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy.types import Text, TypeDecorator

from app.config import settings

logger = structlog.get_logger()

PREFIX = "enc:v1:"


@lru_cache(maxsize=1)
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in (settings.TOKEN_ENCRYPTION_KEY or "").split(",") if k.strip()]
    if not keys:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is not set; refusing to store credentials unencrypted")
    return MultiFernet([Fernet(k) for k in keys])


def encrypt_secret(value: Optional[str]) -> Optional[str]:
    if value is None or value.startswith(PREFIX):
        return value
    return PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: Optional[str]) -> Optional[str]:
    if value is None or not value.startswith(PREFIX):
        return value
    return _fernet().decrypt(value[len(PREFIX):].encode()).decode()


class EncryptedText(TypeDecorator):
    """Text column that is encrypted in the database and plain in Python."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_secret(value)

    def process_result_value(self, value, dialect):
        # A value no configured key can open (wrong key, bad restore, half-done rotation)
        # reads as "not connected" so the user can reconnect; raising would break every
        # query that loads the user, including the all-user scans.
        try:
            return decrypt_secret(value)
        except InvalidToken:
            logger.error("credential_decrypt_failed")
            return None
