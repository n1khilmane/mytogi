"""v2.2 §3.5 — Postgres-backed cache for the composed-commitment description
LLM call.

- Key: SHA-256 hex digest. The caller composes the digest input.
- TTL: applied lazily at read time. Expired rows are returned as misses; a
  janitor can sweep them later.
- Survives restarts; usable from multiple workers.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.config import settings
from app.models import LlmDescriptionCache

logger = structlog.get_logger()


def build_key(*parts: str) -> str:
    """Compose a SHA-256 hex digest from arbitrary string parts. Parts are joined
    with a non-printable separator so a part containing the separator can't
    collide with a different decomposition."""
    joined = "\x1f".join(parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def get(db: Session, key: str) -> Optional[str]:
    """Return the cached response for `key`, or None on miss / expired entry.

    Expiration is applied lazily: an expired row is treated as a miss but is NOT
    deleted here (so we don't pay the write cost on every read). Run a periodic
    sweep against created_at < now - ttl to reclaim rows.
    """
    row = db.query(LlmDescriptionCache).filter(LlmDescriptionCache.key == key).first()
    if row is None:
        return None

    ttl = timedelta(seconds=settings.COMPOSITION_DESCRIPTION_CACHE_TTL_SECONDS)
    now = datetime.now(timezone.utc)
    created = row.createdAt
    # Some Postgres drivers return naive datetimes when the timezone metadata is
    # stripped by an old migration. Coerce to aware for safe subtraction.
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if now - created > ttl:
        return None
    return row.response


def put(
    db: Session,
    key: str,
    response: str,
    model_name: Optional[str] = None,
    prompt_version: Optional[str] = None,
) -> None:
    """Upsert a cache row. ON CONFLICT updates response + createdAt to refresh
    the TTL on re-write (lets us re-cache a corrected response after a stale hit
    is invalidated by a downstream telemetry signal)."""
    stmt = pg_insert(LlmDescriptionCache).values(
        key=key,
        response=response,
        modelName=model_name,
        promptVersion=prompt_version,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"],
        set_={
            "response": stmt.excluded.response,
            "modelName": stmt.excluded.modelName,
            "promptVersion": stmt.excluded.promptVersion,
            "createdAt": datetime.now(timezone.utc),
        },
    )
    db.execute(stmt)


def sweep_expired(db: Session) -> int:
    """Delete expired rows. Returns count removed. Call from a periodic Celery
    task or a maintenance script."""
    ttl = timedelta(seconds=settings.COMPOSITION_DESCRIPTION_CACHE_TTL_SECONDS)
    cutoff = datetime.now(timezone.utc) - ttl
    rows = db.query(LlmDescriptionCache).filter(LlmDescriptionCache.createdAt < cutoff).delete(
        synchronize_session=False
    )
    return int(rows or 0)
