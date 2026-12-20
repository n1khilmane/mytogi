"""Celery background tasks."""
import asyncio
import time
import uuid as uuid_mod
from datetime import datetime, timedelta, timezone

import redis as redis_lib
import structlog
from sqlalchemy import and_, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.jobs.celery_app import celery_app
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    EmailProcessed,
    User,
)
from app.services.followups.followups import check_follow_ups
from app.services.gmail.gmail import scan_emails_for_user, sync_read_state_for_user
from app.services.meetings.meetings import scan_meetings_for_user

logger = structlog.get_logger()

# Redis lock expiry — hard ceiling on how long a scan can hold the lock.
# If the worker crashes mid-scan the lock auto-releases after this many seconds,
# preventing a permanent deadlock. Set well above the longest expected scan time.
_SCAN_LOCK_EXPIRY_SECONDS = 5 * 60  # 5 minutes


def _redis():
    """Return a Redis client using the same URL as the Celery broker."""
    return redis_lib.from_url(settings.REDIS_URL, decode_responses=True)


def get_db() -> Session:
    """Get database session for background tasks."""
    return SessionLocal()


def _scan_user_lock_key(user_id: str) -> str:
    return f"togi:lock:scan:{user_id}"


def _enqueue_user_scans() -> dict:
    """Fan-out path (ENABLE_SCAN_FANOUT): enqueue one `scan_user` task per user.

    Cheap: one SELECT users + N publishes. Overlap protection is the per-user
    lock inside `scan_user`; `expires` drops stale tasks if the scan queue backs up.
    """
    db = get_db()
    try:
        user_ids = [
            str(row[0]) for row in db.query(User.id).filter(
                User.googleAccessToken.isnot(None)
            ).all()
        ]
    finally:
        db.close()

    expires = settings.EMAIL_SCAN_INTERVAL_SECONDS * 3
    for user_id in user_ids:
        scan_user.apply_async(args=[user_id], expires=expires)

    logger.info("Email scan fan-out enqueued", users=len(user_ids), expires_s=expires)
    return {"users": len(user_ids), "enqueued": len(user_ids), "fanout": True}


@celery_app.task(name='app.jobs.tasks.scan_emails')
def scan_emails():
    """
    Scan emails for all users with Google tokens.

    This task runs periodically via Celery Beat.

    With ENABLE_SCAN_FANOUT the task only enqueues one `scan_user` per user
    (see `_enqueue_user_scans`). Otherwise (legacy) it scans every user serially:

    A Redis distributed lock prevents overlapping executions when the scan
    interval is shorter than the scan duration (e.g. 30s interval, 15s scan).
    The lock also ensures only one Gemini API call chain runs at a time,
    preventing rate-limit collisions and DB deadlocks.
    """
    if settings.ENABLE_SCAN_FANOUT:
        return _enqueue_user_scans()

    r = _redis()
    lock_key = "togi:lock:scan_emails"

    # nx=True: only set if key does not exist (atomic test-and-set)
    # ex=: auto-expire so a crashed worker never leaves a permanent lock
    acquired = r.set(lock_key, "1", nx=True, ex=_SCAN_LOCK_EXPIRY_SECONDS)
    if not acquired:
        logger.info("Email scan already running — skipping this tick")
        return {"skipped": True, "reason": "scan_already_running"}

    started = time.monotonic()
    db = get_db()
    try:
        # Get all users with Google tokens
        users = db.query(User).filter(
            User.googleAccessToken.isnot(None)
        ).all()

        total_processed = 0
        total_suggestions = 0

        for user in users:
            try:
                # Run async function in sync context
                result = asyncio.run(scan_emails_for_user(str(user.id), db))
                total_processed += result.get('processed', 0)
                total_suggestions += result.get('suggestionsCreated', 0)

            except Exception as e:
                logger.error(
                    "Error scanning emails for user",
                    user_id=str(user.id),
                    error=str(e)
                )
                continue

        duration_s = round(time.monotonic() - started, 2)
        logger.info(
            "Email scan batch completed",
            users=len(users),
            processed=total_processed,
            suggestions=total_suggestions,
            duration_s=duration_s,
            interval_s=settings.EMAIL_SCAN_INTERVAL_SECONDS,
        )

        return {
            "users": len(users),
            "processed": total_processed,
            "suggestions": total_suggestions,
            "duration_s": duration_s,
        }

    finally:
        db.close()
        r.delete(lock_key)  # Release lock immediately after scan completes


@celery_app.task(
    name='app.jobs.tasks.scan_user',
    time_limit=_SCAN_LOCK_EXPIRY_SECONDS,
    soft_time_limit=_SCAN_LOCK_EXPIRY_SECONDS - 30,
)
def scan_user(user_id: str):
    """Per-user scan unit for the fan-out path (ENABLE_SCAN_FANOUT).

    Runs the inbox + Ch2 sent scan (`scan_emails_for_user`) and the incremental
    sent-history refresh (`_scan_sent_for_user`) for ONE user under a per-user
    Redis lock. Lock TTL == task hard time limit, so a killed task can never
    leave a user permanently locked. Safe to run with worker concurrency > 1:
    two tasks never touch the same user at once.
    """
    r = _redis()
    lock_key = _scan_user_lock_key(user_id)
    if not r.set(lock_key, "1", nx=True, ex=_SCAN_LOCK_EXPIRY_SECONDS):
        logger.info("User scan already running — skipping", user_id=user_id)
        return {"skipped": True, "reason": "scan_already_running", "user_id": user_id}

    started = time.monotonic()
    db = get_db()
    result: dict = {"user_id": user_id}
    try:
        # Re-check the token: enumeration happened up to `expires` earlier and
        # the user may have disconnected Google since.
        user = db.query(User).filter(User.id == user_id).first()
        if user is None or user.googleAccessToken is None:
            result.update(skipped=True, reason="no_google_token")
            return result

        # Mirror the legacy loop's per-step isolation: a failing inbox scan is
        # logged and reported, not raised (Celery would otherwise mark the task
        # failed and skip the sent-history refresh).
        try:
            scan_result = asyncio.run(scan_emails_for_user(user_id, db))
            result["processed"] = scan_result.get("processed", 0)
            result["suggestions"] = scan_result.get("suggestionsCreated", 0)
        except Exception as e:
            logger.error("Error scanning emails for user", user_id=user_id, error=str(e))
            result["error"] = str(e)

        if user.sentBackfillStatus == "complete":
            try:
                result["sent_domains"] = _scan_sent_for_user(db, user)
            except Exception as e:
                logger.warning("scan_sent_emails_user_failed", user_id=user_id, error=str(e))

        result["duration_s"] = round(time.monotonic() - started, 2)
        logger.info("User scan completed", **result)
        return result
    finally:
        db.close()
        r.delete(lock_key)


@celery_app.task(name='app.jobs.tasks.scan_emails_for_user')
def scan_emails_for_user_task(user_id: str):
    """
    Scan emails for a specific user.

    Args:
        user_id: User ID to scan emails for
    """
    db = get_db()
    try:
        result = asyncio.run(scan_emails_for_user(user_id, db))
        logger.info("Email scan completed for user", user_id=user_id, result=result)
        return result
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.scan_meetings')
def scan_meetings():
    """
    Scan meetings for all users with Google tokens.

    This task runs periodically via Celery Beat.
    """
    db = get_db()
    try:
        # Get all users with Google tokens
        users = db.query(User).filter(
            User.googleAccessToken.isnot(None)
        ).all()

        total_processed = 0
        total_suggestions = 0

        for user in users:
            try:
                # Run async function in sync context
                result = asyncio.run(scan_meetings_for_user(str(user.id), db))
                total_processed += result.get('processed', 0)
                total_suggestions += result.get('suggestionsCreated', 0)

            except Exception as e:
                logger.error(
                    "Error scanning meetings for user",
                    user_id=str(user.id),
                    error=str(e)
                )
                continue

        logger.info(
            "Meeting scan batch completed",
            users=len(users),
            processed=total_processed,
            suggestions=total_suggestions
        )

        return {
            "users": len(users),
            "processed": total_processed,
            "suggestions": total_suggestions
        }

    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.scan_meetings_for_user')
def scan_meetings_for_user_task(user_id: str):
    """
    Scan meetings for a specific user.

    Args:
        user_id: User ID to scan meetings for
    """
    db = get_db()
    try:
        result = asyncio.run(scan_meetings_for_user(user_id, db))
        logger.info("Meeting scan completed for user", user_id=user_id, result=result)
        return result
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.check_followups')
def check_followups():
    """
    Check follow-ups for all users.

    This task runs periodically via Celery Beat.
    """
    db = get_db()
    try:
        # Get all users
        users = db.query(User).all()

        total_escalated = 0
        total_checked = 0

        for user in users:
            try:
                # Run async function in sync context
                result = asyncio.run(check_follow_ups(str(user.id), db))
                total_escalated += result.get('escalated', 0)
                total_checked += result.get('checked', 0)

            except Exception as e:
                logger.error(
                    "Error checking follow-ups for user",
                    user_id=str(user.id),
                    error=str(e)
                )
                continue

        logger.info(
            "Follow-up check batch completed",
            users=len(users),
            escalated=total_escalated,
            checked=total_checked
        )

        return {
            "users": len(users),
            "escalated": total_escalated,
            "checked": total_checked
        }

    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.check_followups_for_user')
def check_followups_for_user_task(user_id: str):
    """
    Check follow-ups for a specific user.

    Args:
        user_id: User ID to check follow-ups for
    """
    db = get_db()
    try:
        result = asyncio.run(check_follow_ups(user_id, db))
        logger.info("Follow-up check completed for user", user_id=user_id, result=result)
        return result
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.sync_gmail_read_state')
def sync_gmail_read_state():
    """Poll Gmail label state for emails with active suggestions across all users.

    Updates EmailProcessed.isRead/readAt/lastReadCheckAt so the expiry task
    can apply the 2-day-after-read rule. Skips emails checked within the last
    25 minutes to control Gmail API quota usage.
    """
    r = _redis()
    lock_key = "togi:lock:sync_read_state"
    acquired = r.set(lock_key, "1", nx=True, ex=_SCAN_LOCK_EXPIRY_SECONDS)
    if not acquired:
        logger.info("Read-state sync already running — skipping this tick")
        return {"skipped": True, "reason": "sync_already_running"}

    db = get_db()
    try:
        users = db.query(User).filter(User.googleAccessToken.isnot(None)).all()
        total_checked = 0
        total_updated = 0
        for user in users:
            try:
                result = asyncio.run(sync_read_state_for_user(str(user.id), db))
                total_checked += result.get("checked", 0)
                total_updated += result.get("updated", 0)
            except Exception as e:
                logger.error(
                    "Error syncing read state for user",
                    user_id=str(user.id),
                    error=str(e),
                )
                continue

        logger.info(
            "Gmail read-state sync completed",
            users=len(users),
            checked=total_checked,
            updated=total_updated,
        )
        return {"users": len(users), "checked": total_checked, "updated": total_updated}
    finally:
        db.close()
        r.delete(lock_key)


@celery_app.task(name='app.jobs.tasks.reevaluate_dormant_contexts')
def reevaluate_dormant_contexts():
    """Periodic re-evaluation of dormant contexts (Spec A §Context Active Determination).

    - Weekly for contexts dormant 14+ days
    - Monthly for contexts dormant 60+ days

    Closure still requires dormancy PLUS a corroborating signal — this task does
    NOT close contexts on dormancy alone. It updates `lastEvaluatedAt` so the
    state machine's `determine_active_state` can see fresh evaluation timestamps.
    """
    from datetime import datetime, timedelta, timezone

    from app.models import Context, ContextActiveState
    from app.services.detection.context_state import (
        apply_active_state,
        determine_active_state,
    )
    db = get_db()
    try:
        now = datetime.now(timezone.utc)
        weekly_cutoff = now - timedelta(days=7)
        candidates = db.query(Context).filter(
            Context.activeState.in_([
                ContextActiveState.active.value,
                ContextActiveState.dormant.value,
            ]),
        ).filter(
            (Context.lastEvaluatedAt.is_(None)) |
            (Context.lastEvaluatedAt < weekly_cutoff)
        ).limit(200).all()

        evaluated = 0
        transitioned = 0
        for ctx in candidates:
            try:
                decision = determine_active_state(db, ctx)
                changed = apply_active_state(db, ctx, decision)
                evaluated += 1
                if changed:
                    transitioned += 1
            except Exception as e:
                logger.warning(
                    "context_reeval_failed",
                    context_id=str(ctx.id), error=str(e),
                )
                continue

        db.commit()
        logger.info(
            "Dormant context re-evaluation completed",
            evaluated=evaluated, transitioned=transitioned,
        )
        return {"evaluated": evaluated, "transitioned": transitioned}
    except Exception as e:
        db.rollback()
        logger.error("Error in dormant context re-evaluation", error=str(e))
        raise
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.decay_unengaged_records')
def decay_unengaged_records():
    """Demote medium_active counterparty records to low_relevance after 14 days
    with no user engagement (Spec A §Decay of Unengaged Records).

    Counter starts from `engagementResetAt` (set on confirm/edit/dismiss) or
    `createdAt` if never engaged. Pipeline evaluations do NOT reset the counter
    — only user actions do.
    """
    from datetime import datetime, timedelta, timezone

    from app.models import (
        Commitment,
        CommitmentEventLog,
        CommitmentEventType,
        CommitmentStatus,
        OutputClass,
        RelevanceTier,
    )
    db = get_db()
    try:
        now = datetime.now(timezone.utc)
        threshold = now - timedelta(days=settings.COUNTERPARTY_DECAY_DAYS)

        rows = db.query(Commitment).filter(
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.relevanceTier == RelevanceTier.medium_active.value,
        ).all()

        demoted = 0
        for c in rows:
            anchor = c.engagementResetAt or c.createdAt
            if anchor is None:
                continue
            if anchor.tzinfo is None:
                anchor = anchor.replace(tzinfo=timezone.utc)
            if anchor < threshold:
                c.relevanceTier = RelevanceTier.low_relevance.value
                c.decayDayCount = (now - anchor).days
                db.add(CommitmentEventLog(
                    commitmentId=c.id,
                    contextId=c.primaryContextId,
                    userId=c.userId,
                    eventType=CommitmentEventType.counterparty_record_decayed,
                    actor="system",
                    payload={
                        "anchor_at": anchor.isoformat(),
                        "days_since_anchor": (now - anchor).days,
                        "prior_tier": "medium_active",
                    },
                ))
                demoted += 1

        db.commit()
        logger.info("Decay sweep completed", demoted=demoted, total=len(rows))
        return {"demoted": demoted}
    except Exception as e:
        db.rollback()
        logger.error("Error in decay sweep", error=str(e))
        raise
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.expire_pending_closures')
def expire_pending_closures():
    """Spec 4 — counterparty closure sweep:
      - expire low-confidence closure_pending_review suggestions older than 7 days
        (revert to current; closure_suggestion_expired), and
      - seal counterparty fulfillment closes past the Undo Window (stamp verification,
        promote engagement pending→confirmed, reset the prior_undo_count forcing).
    """
    from app.services.detection.counterparty_closure_service import (
        expire_pending_closures as _expire,
    )
    from app.services.detection.counterparty_closure_service import (
        seal_counterparty_closures as _seal,
    )
    db = get_db()
    try:
        expired = _expire(db)
        sealed = _seal(db)
        db.commit()
        logger.info("Counterparty closure sweep", expired=expired, sealed=sealed)
        return {"expired": expired, "sealed": sealed}
    except Exception as e:
        db.rollback()
        logger.error("Error in counterparty closure sweep", error=str(e))
        raise
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.generate_followup_drafts')
def generate_followup_drafts():
    """Spec 5 — generate follow-up email drafts for overdue counterparty dependencies.

    Per user: identify eligible (counterparty+context) groups (trigger sweep, incl. the
    30-day staleness gate), then for each fetch thread history, lazily infer role, and
    persist a Kit-generated draft (status=ready). No email is sent here.
    """
    from app.config import settings
    from app.services.followup.draft_generator import (
        fetch_thread_excerpt,
        generate_draft_for_candidate,
    )
    from app.services.followup.followup_service import detect_failed_followups
    from app.services.followup.trigger import find_followup_candidates
    db = get_db()
    try:
        users = db.query(User).filter(User.googleAccessToken.isnot(None)).all()
        generated = 0
        for user in users:
            try:
                # Failed-follow-up detection first — escalates decay + re-enables drafting.
                detect_failed_followups(db, user_id=user.id)
                candidates = find_followup_candidates(db, user_id=user.id)
                db.commit()  # persist failed/staleness transitions even when no drafts follow
            except Exception as e:
                db.rollback()
                logger.warning("followup_user_sweep_failed", user_id=str(user.id), error=str(e))
                continue
            for cand in candidates:
                try:
                    excerpt = asyncio.run(
                        fetch_thread_excerpt(user, cand.thread_id, db, settings.FOLLOWUP_THREAD_FLOOR)
                    )
                    draft = generate_draft_for_candidate(db, user=user, candidate=cand, thread_excerpt=excerpt)
                    if draft is not None:
                        db.commit()
                        generated += 1
                    else:
                        db.rollback()
                except Exception as e:
                    db.rollback()
                    logger.warning("followup_candidate_failed", user_id=str(user.id), error=str(e))
        logger.info("Follow-up draft generation completed", generated=generated)
        return {"generated": generated}
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.seal_followup_drafts')
def seal_followup_drafts():
    """Spec 5 — active-draft maintenance sweep over ready + awaiting_mark_sent drafts:
      - supersede drafts whose deps closed or whose date was pushed later (reconcile),
      - awaiting_mark_sent: seal as sent when the user's outbound is detected; on timeout
        with no outbound, revert to ready,
      - ready: a user outbound on the thread is a MANUAL follow-up → auto-reject + reset.
    """
    from datetime import timezone

    from app.models import FollowupDraft, FollowupDraftStatus
    from app.services.detection.inferred_dates import utc_now
    from app.services.followup.followup_service import (
        handle_manual_followup,
        reconcile_draft,
        resolve_mark_sent_timeout,
        seal_sent,
    )
    from app.services.followup.thread_signals import outbound_on_thread_since
    db = get_db()
    try:
        now = utc_now()
        drafts = db.query(FollowupDraft).filter(
            FollowupDraft.status.in_([
                FollowupDraftStatus.ready, FollowupDraftStatus.awaiting_mark_sent,
            ]),
        ).all()
        sealed = reverted = manual = superseded = 0
        for d in drafts:
            try:
                # Supersession reconciliation first (deps closed / date pushed later).
                if reconcile_draft(db, draft=d, now=now) is not None:
                    superseded += 1
                    db.commit()
                    continue

                outbound = outbound_on_thread_since(
                    db, user_id=d.userId, thread_id=d.threadId, since=d.generatedAt,
                )
                if d.status == FollowupDraftStatus.awaiting_mark_sent:
                    if outbound is not None:
                        seal_sent(db, draft=d, now=now, via="auto")
                        sealed += 1
                    else:
                        deadline = d.markSentDeadline
                        if deadline is not None:
                            if deadline.tzinfo is None:
                                deadline = deadline.replace(tzinfo=timezone.utc)
                            if now > deadline:
                                resolve_mark_sent_timeout(db, draft=d, outbound_found=False, now=now)
                                reverted += 1
                elif d.status == FollowupDraftStatus.ready and outbound is not None:
                    # User sent their own follow-up while the draft sat ready → manual.
                    handle_manual_followup(db, draft=d, now=now)
                    manual += 1
                db.commit()
            except Exception as e:
                db.rollback()
                logger.warning("followup_seal_failed", draft_id=str(d.id), error=str(e))
        logger.info("Follow-up maintenance sweep",
                    sealed=sealed, reverted=reverted, manual=manual, superseded=superseded)
        return {"sealed": sealed, "reverted": reverted, "manual": manual, "superseded": superseded}
    finally:
        db.close()


# Expiry windows (shared lifecycle rules; previously also used by the retired
# AISuggestion expiry job).
_EXPIRE_AFTER_READ = timedelta(days=2)
_EXPIRE_UNREAD_AGE = timedelta(days=7)


@celery_app.task(name='app.jobs.tasks.expire_stale_commitments')
def expire_stale_commitments():
    """Soft-dismiss commitments per the same lifecycle rules as the legacy AISuggestion job.

    - Email read & user took no action within 2 days -> expiryReason='read_no_action'
    - Email never read & commitment older than 7 days -> expiryReason='unread_aged'

    Sets status=dismissed, expiredAt, dismissedAt, expiryReason. Skips commitments
    that have been accepted/dismissed in the meantime via a conditional UPDATE.
    Email-sourced only — meeting-sourced commitments are not expired by read-state
    rules (no read-state concept on a calendar event).
    """
    db = get_db()
    try:
        now = datetime.now(timezone.utc)
        rows = (
            db.query(Commitment, EmailProcessed)
            .outerjoin(EmailProcessed, (EmailProcessed.emailId == Commitment.sourceId) & (EmailProcessed.userId == Commitment.userId))
            .filter(
                Commitment.status == CommitmentStatus.detected,
                Commitment.acceptedAt.is_(None),
                Commitment.dismissedAt.is_(None),
                Commitment.sourceType == 'email',
            )
            .all()
        )

        expired_read = 0
        expired_aged = 0
        for c, e in rows:
            reason = None
            if e is not None and e.isRead and e.readAt is not None:
                read_at = e.readAt if e.readAt.tzinfo else e.readAt.replace(tzinfo=timezone.utc)
                if now - read_at >= _EXPIRE_AFTER_READ:
                    reason = "read_no_action"
            if reason is None:
                created_at = c.createdAt if c.createdAt.tzinfo else c.createdAt.replace(tzinfo=timezone.utc)
                if (e is None or not e.isRead) and now - created_at >= _EXPIRE_UNREAD_AGE:
                    reason = "unread_aged"
            if reason is None:
                continue

            stmt = (
                update(Commitment)
                .where(
                    and_(
                        Commitment.id == c.id,
                        Commitment.status == CommitmentStatus.detected,
                        Commitment.acceptedAt.is_(None),
                        Commitment.dismissedAt.is_(None),
                    )
                )
                .values(
                    status=CommitmentStatus.dismissed,
                    expiredAt=now,
                    dismissedAt=now,
                    expiryReason=reason,
                )
            )
            result = db.execute(stmt)
            if result.rowcount == 0:
                continue
            if reason == "read_no_action":
                expired_read += 1
            else:
                expired_aged += 1

            db.add(
                CommitmentEventLog(
                    id=uuid_mod.uuid4(),
                    commitmentId=c.id,
                    userId=c.userId,
                    eventType=CommitmentEventType.status_changed,
                    actor="system",
                    payload={"action": "expired", "reason": reason},
                )
            )

        db.commit()
        logger.info(
            "Commitment expiry pass completed",
            scanned=len(rows),
            expired_read=expired_read,
            expired_aged=expired_aged,
        )
        return {
            "scanned": len(rows),
            "expired_read_no_action": expired_read,
            "expired_unread_aged": expired_aged,
        }
    except Exception as e:
        db.rollback()
        logger.error("Error in expire_stale_commitments", error=str(e))
        raise
    finally:
        db.close()


# Note: read-state sync for commitments is handled by the existing
# `sync_gmail_read_state` task — `sync_read_state_for_user` was extended to
# union active AISuggestion + active Commitment source IDs, so both pipelines
# share a single Celery job. After Phase 2 disables the legacy pipeline, the
# AISuggestion side of that union becomes a no-op naturally.


# ============================================================================
# v2.2 Detection Fixes — Sent-folder backfill for sender_reply_history
# ============================================================================

@celery_app.task(name='app.jobs.tasks.backfill_sent_history')
def backfill_sent_history_task(user_id: str):
    """Build the user's sender_reply_history index from their Sent folder.

    Enqueued from the Google OAuth callback the first time a user connects
    Gmail. Walks the last SENT_BACKFILL_DAYS of Sent messages, extracts
    recipient domains, and upserts one row per unique domain.
    """
    from app.services.gmail.gmail import get_gmail_service
    from app.services.gmail.sent_history import backfill_sent_history

    db = get_db()
    try:
        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.googleAccessToken:
            logger.warning("backfill_sent_history skipped — no user or token", user_id=user_id)
            return {"skipped": True}
        gmail = asyncio.run(get_gmail_service(user, db))
        domains = asyncio.run(backfill_sent_history(db, user.id, gmail))
        return {"user_id": user_id, "unique_domains": domains}
    except Exception as e:
        logger.error("backfill_sent_history failed", user_id=user_id, error=str(e))
        # Mark failed so the user can be retried; the service already does this
        # on inner exceptions, but a top-level crash (e.g. token refresh) bypasses
        # it — make sure status is consistent.
        try:
            user = db.query(User).filter(User.id == user_id).first()
            if user is not None and user.sentBackfillStatus in (None, "pending", "running"):
                user.sentBackfillStatus = "failed"
                db.commit()
        except Exception:
            db.rollback()
        raise
    finally:
        db.close()


def _scan_sent_for_user(db: Session, user: User) -> int:
    """Incremental sender_reply_history refresh for ONE user.

    Walks the Sent folder back to the most recent lastRepliedAt we have on file
    (capped at 7 days, 1h overlap) and upserts any new recipient domains.
    Returns the number of distinct new recipient domains seen.
    """
    from sqlalchemy import func as sa_func

    from app.models import SenderReplyHistory
    from app.services.gmail.gmail import get_gmail_service
    from app.services.gmail.sent_history import _extract_domains, _fetch_sent_headers, record_outbound

    latest = db.query(sa_func.max(SenderReplyHistory.lastRepliedAt)).filter(
        SenderReplyHistory.userId == user.id
    ).scalar()
    if latest is None:
        since = datetime.now(timezone.utc) - timedelta(days=7)
    else:
        since = latest if latest.tzinfo else latest.replace(tzinfo=timezone.utc)
        since = since - timedelta(hours=1)  # small overlap to avoid edge gaps
    gmail = asyncio.run(get_gmail_service(user, db))
    # Don't flip user.sentBackfillStatus during incremental — small cap so it
    # only walks recent mail.
    user_domain = user.email.split("@", 1)[1].lower() if "@" in (user.email or "") else ""
    unique = set()
    for h in _fetch_sent_headers(gmail, since, 500):
        for d in _extract_domains(h["to"]) + _extract_domains(h["cc"]):
            if d and d != user_domain:
                unique.add(d)
    if unique:
        record_outbound(db, user.id, unique)
        db.commit()
    return len(unique)


@celery_app.task(name='app.jobs.tasks.scan_sent_emails')
def scan_sent_emails():
    """Incremental update of sender_reply_history from recently-sent mail.

    Legacy all-users loop (every 15s). With ENABLE_SCAN_FANOUT this work runs
    inside each user's `scan_user` task and this task is a no-op.
    """
    if settings.ENABLE_SCAN_FANOUT:
        return {"skipped": True, "reason": "folded_into_scan_user"}

    started = time.monotonic()
    db = get_db()
    try:
        users = db.query(User).filter(
            User.googleAccessToken.isnot(None),
            User.sentBackfillStatus == "complete",
        ).all()
        for user in users:
            try:
                _scan_sent_for_user(db, user)
            except Exception as e:
                logger.warning("scan_sent_emails_user_failed", user_id=str(user.id), error=str(e))
                continue
        duration_s = round(time.monotonic() - started, 2)
        logger.info("Sent scan batch completed", users=len(users), duration_s=duration_s)
        return {"users": len(users), "duration_s": duration_s}
    finally:
        db.close()


# ============================================================================
# Completion Detection — confirm-prompt expiry sweep
# ============================================================================

@celery_app.task(name='app.jobs.tasks.expire_completion_prompts')
def expire_completion_prompts():
    """Mark stale completion confirm-prompts as expired.

    Two timers per prompt, whichever fires first:
      - Hard expiry: COMPLETION_PROMPT_EXPIRY_DAYS (default 5) after prompt creation.
      - Post-view expiry: COMPLETION_PROMPT_VIEWED_EXPIRY_DAYS (default 2) after
        the first completion_confirm_viewed event for the same commitment.

    Expired prompts get a `completion_confirm_expired` follow-up event and the
    (artifact, channel) pair is added to closureSuppressed so re-scans don't
    rebuild the same prompt the user already ignored.

    Idempotent: prompts that already have a terminal follow-up are skipped.
    """
    db = get_db()
    try:
        now = datetime.now(timezone.utc)
        hard_cutoff = now - timedelta(days=settings.COMPLETION_PROMPT_EXPIRY_DAYS)
        view_cutoff = now - timedelta(days=settings.COMPLETION_PROMPT_VIEWED_EXPIRY_DAYS)

        # Pull recent prompt events. Don't scan all-time; bound to a window
        # somewhat larger than the hard expiry so we don't miss off-by-one cases.
        scan_floor = now - timedelta(days=settings.COMPLETION_PROMPT_EXPIRY_DAYS + 2)
        prompt_events = (
            db.query(CommitmentEventLog)
            .filter(
                CommitmentEventLog.eventType.in_([
                    CommitmentEventType.completion_confirm_prompted,
                    CommitmentEventType.completion_partial_prompted,
                ]),
                CommitmentEventLog.createdAt >= scan_floor,
            )
            .all()
        )

        if not prompt_events:
            return {"scanned": 0, "expired": 0}

        # Only surfaced=true prompts can expire; below-threshold rows are
        # training-only and never displayed to the user.
        surfaced = [
            ev for ev in prompt_events
            if (ev.payload or {}).get("surfaced", False)
        ]
        if not surfaced:
            return {"scanned": len(prompt_events), "expired": 0}

        commitment_ids = {ev.commitmentId for ev in surfaced if ev.commitmentId}

        # Fetch all terminal events for these commitments so we can skip prompts
        # already resolved (accepted/dismissed/auto-closed/expired/undone).
        terminal_types = {
            CommitmentEventType.completion_confirm_accepted,
            CommitmentEventType.completion_confirm_dismissed,
            CommitmentEventType.completion_confirm_expired,
            CommitmentEventType.completion_auto_closed,
            CommitmentEventType.completion_manual,
            CommitmentEventType.completion_undo,
        }
        terminal_events = (
            db.query(CommitmentEventLog)
            .filter(
                CommitmentEventLog.commitmentId.in_(commitment_ids),
                CommitmentEventLog.eventType.in_(terminal_types),
            )
            .all()
        )
        # commitment_id -> set of (event_type, created_at)
        resolved_at: dict = {}
        for ev in terminal_events:
            prev = resolved_at.get(ev.commitmentId)
            if prev is None or ev.createdAt > prev:
                resolved_at[ev.commitmentId] = ev.createdAt

        # First view per commitment for the post-view expiry.
        viewed_events = (
            db.query(CommitmentEventLog)
            .filter(
                CommitmentEventLog.commitmentId.in_(commitment_ids),
                CommitmentEventLog.eventType == CommitmentEventType.completion_confirm_viewed,
            )
            .all()
        )
        first_viewed: dict = {}
        for ev in viewed_events:
            prev = first_viewed.get(ev.commitmentId)
            if prev is None or ev.createdAt < prev:
                first_viewed[ev.commitmentId] = ev.createdAt

        # Hydrate commitments so we can update closureSuppressed.
        commitments_by_id = {
            c.id: c for c in db.query(Commitment).filter(
                Commitment.id.in_(commitment_ids),
            ).all()
        }

        expired_count = 0
        seen_commitments: set = set()
        for ev in surfaced:
            cid = ev.commitmentId
            if cid is None or cid in seen_commitments:
                continue
            # Already resolved (anything newer than the prompt seals it)
            term_at = resolved_at.get(cid)
            if term_at is not None and term_at >= ev.createdAt:
                seen_commitments.add(cid)
                continue

            created = ev.createdAt if ev.createdAt.tzinfo else ev.createdAt.replace(tzinfo=timezone.utc)
            first_view = first_viewed.get(cid)
            if first_view is not None and first_view.tzinfo is None:
                first_view = first_view.replace(tzinfo=timezone.utc)

            should_expire = False
            reason = None
            if created < hard_cutoff:
                should_expire = True
                reason = "hard_expiry"
            elif first_view is not None and first_view < view_cutoff:
                should_expire = True
                reason = "viewed_no_action"

            if not should_expire:
                continue

            commitment = commitments_by_id.get(cid)
            if commitment is None:
                continue

            payload = ev.payload or {}
            artifact_id = payload.get("artifact_id")
            channel = payload.get("channel")

            # Suppress the (artifact, channel) pair so re-scans don't recreate
            # the same prompt the user already ignored.
            if artifact_id and channel:
                suppressed = list(commitment.closureSuppressed or [])
                entry = {"artifactId": artifact_id, "channel": channel}
                if entry not in suppressed:
                    suppressed.append(entry)
                commitment.closureSuppressed = suppressed

            db.add(CommitmentEventLog(
                id=uuid_mod.uuid4(),
                commitmentId=commitment.id,
                userId=commitment.userId,
                eventType=CommitmentEventType.completion_confirm_expired,
                actor="system",
                payload={
                    "reason": reason,
                    "artifact_id": artifact_id,
                    "channel": channel,
                    "prompt_event_id": str(ev.id),
                },
            ))
            seen_commitments.add(cid)
            expired_count += 1

        db.commit()
        logger.info(
            "completion_prompts_expiry_pass",
            scanned=len(surfaced),
            expired=expired_count,
        )
        return {"scanned": len(surfaced), "expired": expired_count}
    except Exception as e:
        db.rollback()
        logger.error("Error in expire_completion_prompts", error=str(e))
        raise
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.prune_auth_sessions')
def prune_auth_sessions() -> int:
    """Daily: delete sign-in sessions expired or revoked more than 7 days ago."""
    from app.sessions import prune
    db = get_db()
    try:
        return prune(db)
    finally:
        db.close()


@celery_app.task(name='app.jobs.tasks.purge_expired_content')
def purge_expired_content() -> dict:
    """Daily (SEC-6): null expired prompts/transcripts, delete old drafts and agent chat."""
    if not settings.RETENTION_PURGE_ENABLED:
        logger.info("purge_expired_content_disabled")
        return {}
    from app.services.retention import purge_expired_content as run
    db = get_db()
    try:
        return run(db)
    finally:
        db.close()
