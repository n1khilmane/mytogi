"""Project Architecture shadow tasks. Scheduled only when ARCHITECTURE_SHADOW_ENABLED.

Each task re-checks the flag, takes a Redis lock (no overlapping runs), opens its own
session, isolates every user, commits per user, and never raises — a shadow failure must
not surface anywhere near the live pipeline. Beat sends them to the dedicated
`architecture` queue (options.queue on each beat entry) so a long run can't delay live
tasks; run a worker with `-Q architecture` to consume it.
"""
import time

import redis as redis_lib

from app.config import settings
from app.database import SessionLocal
from app.jobs.celery_app import celery_app
from app.models import User
from app.utils import get_logger

logger = get_logger()


_LOCK_SECONDS = 60 * 60  # hard ceiling; a crashed worker never holds the lock longer


def _for_each_user(step_name: str, step) -> dict:
    if not settings.ARCHITECTURE_SHADOW_ENABLED:
        return {"skipped": "flag_off"}
    lock = redis_lib.from_url(settings.REDIS_URL, decode_responses=True)
    lock_key = f"togi:lock:architecture:{step_name}"
    if not lock.set(lock_key, "1", nx=True, ex=_LOCK_SECONDS):
        return {"skipped": "already_running"}
    try:
        return _run(step_name, step)
    finally:
        lock.delete(lock_key)


def _run(step_name: str, step) -> dict:
    started = time.monotonic()
    ok = failed = 0
    db = SessionLocal()
    try:
        user_ids = [row[0] for row in db.query(User.id).all()]
        for user_id in user_ids:
            try:
                user = db.get(User, user_id)
                step(db, user)
                db.commit()
                ok += 1
            except Exception as exc:  # noqa: BLE001 — shadow: log and move on
                db.rollback()
                failed += 1
                logger.warning("architecture_shadow_failed", step=step_name, user_id=str(user_id), error=str(exc))
    finally:
        db.close()
    result = {"ok": ok, "failed": failed, "duration_s": round(time.monotonic() - started, 2)}
    logger.info("architecture_shadow_done", step=step_name, **result)
    return result


@celery_app.task(name="app.jobs.architecture.sync_people")
def sync_people():
    """Organization membership + Person fields from org chart and profile."""
    from app.services.architecture.people import sync_people as _sync

    return _for_each_user("sync_people", _sync)


@celery_app.task(name="app.jobs.architecture.project_commitments")
def project_commitments():
    """Holder / owed to / requested by, lifecycle History and initiative for each commitment."""
    from app.services.architecture.projector import project_user

    return _for_each_user("project_commitments", project_user)


@celery_app.task(name="app.jobs.architecture.classify_commitments")
def classify_commitments():
    """Judgment fields for projected commitments; capped per user per run."""
    from app.services.architecture.classifier import classify_user

    return _for_each_user("classify_commitments", classify_user)
