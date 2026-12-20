"""Process-wide shared Redis client (rollout 04 phase 1).

One `redis.Redis` per process, created lazily on first use so that nothing is
opened at import time (safe under uvicorn worker spawn and Celery prefork — a
pool created in a parent before fork would be shared across children).

Every request-path / service caller goes through `get_redis()` instead of
`redis.from_url(...)` per call, which previously opened a fresh connection pool
on each call (routes/gmail.py redetect status, services/gmail scan, health).

Celery tasks in `app/jobs/tasks.py` keep their own `_redis()` factory: a
worker process may fork after import, and a per-task client is cheap there.
"""
from typing import Optional

import redis

from app.config import settings

_client: Optional[redis.Redis] = None


def get_redis() -> redis.Redis:
    """Return the shared client for this process (decode_responses=True)."""
    global _client
    if _client is None:
        _client = redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
        )
    return _client


def reset_redis_client() -> None:
    """Drop the cached client (tests, or after a config change)."""
    global _client
    if _client is not None:
        try:
            _client.close()
        except Exception:
            pass
    _client = None
