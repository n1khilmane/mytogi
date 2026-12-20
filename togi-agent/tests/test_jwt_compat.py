"""SEC-12: python-jose -> PyJWT. Tokens written the old way (hand-built HS256 here, so the
test does not depend on the library under test) must still verify, bad ones must not."""
import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi import HTTPException

from app.auth import verify_token
from app.config import settings


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _token(claims: dict, secret: str = None, alg: str = "HS256") -> str:
    secret = secret or settings.JWT_SECRET
    header = _b64(json.dumps({"alg": alg, "typ": "JWT"}, separators=(",", ":")).encode())
    body = _b64(json.dumps(claims, separators=(",", ":")).encode())
    digest = {"HS256": hashlib.sha256, "HS512": hashlib.sha512}[alg]
    sig = hmac.new(secret.encode(), f"{header}.{body}".encode(), digest).digest()
    return f"{header}.{body}.{_b64(sig)}"


def test_existing_token_verifies():
    claims = verify_token(_token({"userId": "u-1", "sid": "s-1", "exp": int(time.time()) + 300}))
    assert claims["userId"] == "u-1" and claims["sid"] == "s-1"


@pytest.mark.parametrize("token", [
    _token({"userId": "u", "exp": int(time.time()) - 10}),
    _token({"userId": "u", "exp": int(time.time()) + 300}, secret="another-secret-xxxxxxx"),
    _token({"userId": "u", "exp": int(time.time()) + 300}, alg="HS512"),
    "garbage",
])
def test_bad_tokens_rejected(token):
    with pytest.raises(HTTPException) as e:
        verify_token(token)
    assert e.value.status_code == 401
