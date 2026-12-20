"""Per-thread "Togi is computing" marker (rollout 06, ENABLE_DETECTION_STATUS).

The sidebar's violet "Checking…" strip needs to know that a scan is working on
the open thread. `EmailProcessed` is written only AFTER detection, so the scan
loops set a short-lived Redis marker when they start on a message and clear it
when they are done (success or failure); the sidebar polls it through
`GET /api/gmail/detection-status` and `thread-context.detection`.

Marked only for messages that will actually be processed (after the dedup and
user-authored skips), never at list time — otherwise every 30 s tick would flash
the strip on threads where nothing runs. A hung scan cannot leave the strip on:
the key expires after DETECTING_TTL_SECONDS. Known gap: there is no marker for
the ≤ one-tick window between a message arriving and the scan picking it up.
"""
from typing import Optional

import structlog

from app.config import settings
from app.redis_client import get_redis

logger = structlog.get_logger()

DETECTING_TTL_SECONDS = 180


def detecting_key(user_id, thread_id: str) -> str:
    return f"togi:detecting:{user_id}:{thread_id}"


def mark_detecting(user_id, thread_id: Optional[str]) -> None:
    """Flag `thread_id` as being scanned for `user_id`. No-op when the flag is off,
    there is no thread, or Redis is unreachable (never fails a scan)."""
    if not settings.ENABLE_DETECTION_STATUS or not thread_id:
        return
    try:
        get_redis().set(detecting_key(user_id, thread_id), "1", ex=DETECTING_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001 — best-effort UI signal
        logger.warning("detecting_mark_failed", error=str(e), thread_id=thread_id)


def clear_detecting(user_id, thread_id: Optional[str]) -> None:
    if not settings.ENABLE_DETECTION_STATUS or not thread_id:
        return
    try:
        get_redis().delete(detecting_key(user_id, thread_id))
    except Exception as e:  # noqa: BLE001
        logger.warning("detecting_clear_failed", error=str(e), thread_id=thread_id)


def is_detecting(user_id, thread_id: Optional[str]) -> bool:
    """True while a scan is working on the thread. False when the flag is off, the
    thread is unknown, or Redis is unreachable."""
    if not settings.ENABLE_DETECTION_STATUS or not thread_id:
        return False
    try:
        return bool(get_redis().exists(detecting_key(user_id, thread_id)))
    except Exception as e:  # noqa: BLE001
        logger.warning("detecting_read_failed", error=str(e), thread_id=thread_id)
        return False
