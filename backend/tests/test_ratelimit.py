"""Rollout 04 phase 1: per-user rate-limit keying + limiter construction."""
from types import SimpleNamespace
from uuid import uuid4

import jwt


def _request(headers=None, host="10.0.0.7"):
    return SimpleNamespace(headers=headers or {}, client=SimpleNamespace(host=host))


def test_key_is_user_id_for_valid_token():
    from app.auth import create_access_token
    from app.ratelimit import user_or_ip

    user_id = str(uuid4())
    token = create_access_token(user_id)
    assert user_or_ip(_request({"authorization": f"Bearer {token}"})) == f"user:{user_id}"


def test_key_falls_back_to_ip_without_token():
    from app.ratelimit import user_or_ip

    assert user_or_ip(_request(host="203.0.113.9")) == "ip:203.0.113.9"


def test_key_falls_back_to_ip_for_forged_token():
    """An unverified decode would let callers choose their own bucket."""
    from app.config import settings
    from app.ratelimit import user_or_ip

    forged = jwt.encode({"userId": "attacker"}, "not-the-real-key", algorithm=settings.JWT_ALGORITHM)
    assert user_or_ip(_request({"authorization": f"Bearer {forged}"}, host="198.51.100.1")) == "ip:198.51.100.1"


def test_key_falls_back_to_ip_when_token_lacks_user_id():
    from app.auth import create_access_token
    from app.config import settings
    from app.ratelimit import user_or_ip

    token = jwt.encode({"sub": "x"}, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    assert user_or_ip(_request({"authorization": f"Bearer {token}"}, host="1.2.3.4")) == "ip:1.2.3.4"
    assert create_access_token  # imported to keep the helper in scope for readers


def test_build_limiter_memory_by_default():
    from limits.storage import MemoryStorage
    from slowapi.util import get_remote_address

    from app.ratelimit import build_limiter, user_or_ip

    limiter = build_limiter()
    assert isinstance(limiter._storage, MemoryStorage)
    assert limiter._key_func is get_remote_address  # legacy keying unless RATE_LIMIT_PER_USER
    assert limiter._default_limits == []
    assert limiter._headers_enabled is False

    assert build_limiter(per_user=True)._key_func is user_or_ip


def test_build_limiter_redis_storage_and_default_limit():
    from limits.storage import RedisStorage

    from app.ratelimit import build_limiter

    limiter = build_limiter(storage_url="redis://localhost:6379/15", default_limit="300/minute")
    assert isinstance(limiter._storage, RedisStorage)
    assert limiter._in_memory_fallback_enabled is True
    assert len(limiter._default_limits) == 1


def test_health_routes_exempt():
    import app.routes.health  # noqa: F401  (registers the @limiter.exempt decorators)
    from app.ratelimit import limiter

    for name in ("health_check", "detailed_health_check", "readiness_check", "liveness_check"):
        assert f"app.routes.health.{name}" in limiter._exempt_routes, name
