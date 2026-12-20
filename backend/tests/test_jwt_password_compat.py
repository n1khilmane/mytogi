"""SEC-12: python-jose -> PyJWT and passlib -> bcrypt must keep existing tokens and hashes valid.

Tokens are built by hand (base64 + HMAC), the way python-jose 3.3.0 wrote them, so these
tests do not depend on the library under test. The passlib hashes were produced by
passlib 1.7.4 before it was removed."""
import base64
import hashlib
import hmac
import json
import time

import jwt
import pytest
from fastapi import HTTPException

from app.auth import create_access_token, hash_password, verify_password, verify_token
from app.config import settings


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _jose_style_token(claims: dict, secret: str = None, alg: str = "HS256") -> str:
    """What python-jose's jwt.encode produced: compact JSON header + claims, HMAC-SHA."""
    secret = secret or settings.JWT_SECRET
    header = _b64(json.dumps({"alg": alg, "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    digest = {"HS256": hashlib.sha256, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode(), f"{header}.{body}".encode(), digest).digest()
    return f"{header}.{body}.{_b64(sig)}"


def test_token_written_by_jose_still_verifies():
    token = _jose_style_token({"userId": "u-1", "sid": "s-1", "exp": int(time.time()) + 300})
    claims = verify_token(token)
    assert claims["userId"] == "u-1" and claims["sid"] == "s-1"


def test_tokens_we_mint_are_standard_hs256():
    token = create_access_token("u-2", session_id="s-2")
    header, body, sig = token.split(".")
    assert json.loads(base64.urlsafe_b64decode(header + "==")) == {"alg": "HS256", "typ": "JWT"}
    expect = hmac.new(settings.JWT_SECRET.encode(), f"{header}.{body}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(sig + "==") == expect
    claims = json.loads(base64.urlsafe_b64decode(body + "=="))
    assert claims["userId"] == "u-2" and claims["sid"] == "s-2" and isinstance(claims["exp"], int)


@pytest.mark.parametrize("token", [
    _jose_style_token({"userId": "u", "exp": int(time.time()) - 10}),                         # expired
    _jose_style_token({"userId": "u", "exp": int(time.time()) + 300}, secret="other-secret-xxxxxxxx"),  # wrong key
    _jose_style_token({"userId": "u", "exp": int(time.time()) + 300}, alg="HS512"),           # alg not allowed
    "not.a.token",
])
def test_bad_tokens_are_rejected(token):
    with pytest.raises(HTTPException) as e:
        verify_token(token)
    assert e.value.status_code == 401


def test_alg_none_is_rejected():
    body = _b64(json.dumps({"userId": "u", "exp": int(time.time()) + 300}).encode())
    token = f"{_b64(json.dumps({'alg': 'none', 'typ': 'JWT'}).encode())}.{body}."
    with pytest.raises(HTTPException):
        verify_token(token)
    with pytest.raises(jwt.PyJWTError):
        jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])


# --- passwords ---

PASSLIB_HASH = "$2b$12$eXhw8As1lCkpO0OomX5s6uTOjW94v67iOjixzeUPMtelEgR9DhQ1S"          # "pw-123456"
PASSLIB_HASH_LONG = "$2b$12$g21OxZr/h9Omt/L9tkwz0uEEgrxI3RsHScM/IwtsTc7g6ot2e17BG"     # "x" * 100
PASSLIB_HASH_UTF8 = "$2b$12$dIo6tIh6kX/zDYv2wKKo/OLfy7OYaxzBxR9yPtYms/6W75/USD7Ue"     # "pässword-ünï"


def test_hashes_written_by_passlib_still_verify():
    assert verify_password("pw-123456", PASSLIB_HASH)
    assert not verify_password("pw-1234567", PASSLIB_HASH)
    assert verify_password("pässword-ünï", PASSLIB_HASH_UTF8)


def test_long_passwords_truncate_at_72_bytes_like_passlib():
    assert verify_password("x" * 100, PASSLIB_HASH_LONG)
    assert verify_password("x" * 72, PASSLIB_HASH_LONG)  # only the first 72 bytes count
    assert hash_password("y" * 200)  # bcrypt>=5 would raise without the truncation


def test_new_hashes_are_2b_cost_12_and_roundtrip():
    h = hash_password("correct horse")
    assert h.startswith("$2b$12$")
    assert verify_password("correct horse", h) and not verify_password("wrong", h)


def test_malformed_hash_is_false_not_500():
    assert verify_password("x", "not-a-bcrypt-hash") is False
