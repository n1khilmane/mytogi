"""Rate limiting configuration (rollout 04 phase 1).

Keying (`RATE_LIMIT_PER_USER`): `user_or_ip` — a request carrying a *valid* Togi
JWT is limited per user id; anything else falls back to the client IP. Per-IP keying alone lets
one office NAT (60 users behind one IP) exhaust a bucket, and per-process
in-memory counters make the effective limit `configured × uvicorn workers`.

Storage: `RATE_LIMIT_STORAGE_URL` (Redis) shares counters across API
processes; empty (default) keeps the legacy in-memory store. With Redis
configured, `in_memory_fallback_enabled` keeps requests flowing if Redis is
down instead of returning 500s.

Default limit: `RATE_LIMIT_DEFAULT` (e.g. "300/minute"). Empty (default) =
only explicitly decorated routes are limited, as before. Non-empty installs
`SlowAPIMiddleware` (see main.py) so every route without its own decorator
gets that per-user ceiling; health endpoints are exempt.

Note: the IP fallback only sees the real client IP if uvicorn trusts nginx's
X-Forwarded-For (`FORWARDED_ALLOW_IPS` in docker-compose.prod.yml).
"""
import jwt
from jwt import PyJWTError
from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.config import settings

# Rate limit configurations
GENERAL_LIMIT = "100/15minutes"  # legacy constant, unused — see settings.RATE_LIMIT_DEFAULT
AUTH_LIMIT = "10/15minutes"      # 10 requests per 15 minutes for auth routes
REFRESH_LIMIT = "120/hour"       # per session id (resolved from the refresh token): ~4/h per open tab
REFRESH_INVALID_IP_LIMIT = "60/hour"  # per IP, only for tokens that name no live session (guessing backstop)


def user_or_ip(request: Request) -> str:
    """Limiter key: `user:<id>` for a valid Bearer JWT, else `ip:<addr>`.

    The signature IS verified — an unverified decode would let a caller pick
    their own bucket and dodge the per-IP limit.
    """
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        try:
            payload = jwt.decode(
                auth_header[7:],
                settings.JWT_SECRET,
                algorithms=[settings.JWT_ALGORITHM],
            )
            user_id = payload.get("userId")
            if user_id:
                return f"user:{user_id}"
        except PyJWTError:
            pass
    return f"ip:{get_remote_address(request)}"


def build_limiter(
    *,
    storage_url: str = "",
    default_limit: str = "",
    per_user: bool = False,
) -> Limiter:
    """Construct the app limiter from settings (factory so tests can vary it).

    Every argument defaults to the legacy behaviour (per-IP key, in-memory
    counters, only decorated routes limited).
    """
    kwargs = {
        "key_func": user_or_ip if per_user else get_remote_address,
        "key_prefix": "togi:rl",
        # headers_enabled stays False: slowapi's header injection requires every
        # limited route to return a starlette Response (or take a `response`
        # param); the gmail routes return dicts/pydantic models and 500 otherwise.
        "headers_enabled": False,
    }
    if storage_url:
        kwargs["storage_uri"] = storage_url
        kwargs["in_memory_fallback_enabled"] = True
    if default_limit:
        kwargs["default_limits"] = [default_limit]
    return Limiter(**kwargs)


limiter = build_limiter(
    storage_url=settings.RATE_LIMIT_STORAGE_URL,
    default_limit=settings.RATE_LIMIT_DEFAULT,
    per_user=settings.RATE_LIMIT_PER_USER,
)
