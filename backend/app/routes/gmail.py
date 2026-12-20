"""Gmail API routes — extension contextual surface, thread fetch, scan triggers."""
import json
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import SessionLocal, get_db
from app.models import (
    AISuggestion,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    EmailProcessed,
    OutputClass,
    User,
)
from app.ratelimit import limiter
from app.realtime import COMMITMENTS_REDETECTED, SUGGESTIONS_REDETECTED, emit_to_user
from app.redis_client import get_redis
from app.schemas import (
    CommitmentDisplayResponse,
    CompletionPromptResponse,
    EmailThreadResponse,
    PendingActionsResponse,
    PendingThread,
    ReplyFollowupResponse,
)
from app.services.gmail.detection_status import is_detecting
from app.services.gmail.gmail import get_thread_for_user, list_thread_message_summaries, scan_emails_for_user
from app.services.intelligence.commitment_response import to_display_list
from app.utils import normalize_gmail_id

logger = structlog.get_logger()
router = APIRouter()

# Rate limits
GMAIL_API_LIMIT = "60/minute"


@router.get("/contextual-suggestions")
@limiter.limit(GMAIL_API_LIMIT)
async def get_contextual_suggestions_gone(
    request: Request,
    messageId: str,
):
    """DEPRECATED — use GET /api/gmail/contextual-commitments instead.

    Returns 410 Gone. The legacy AISuggestion pipeline has been retired.
    """
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Endpoint deprecated. Use /api/gmail/contextual-commitments instead.",
        headers={
            "Deprecation": "true",
            "Sunset": "2026-04-27",
            "Link": '</api/gmail/contextual-commitments>; rel="successor-version"',
        },
    )


def _contextual_commitments_payload(
    db: Session,
    current_user: User,
    messageId: str,
    threadId: Optional[str] = None,
    includeCounterparty: bool = False,
) -> List[CommitmentDisplayResponse]:
    """Return active commitments for a Gmail message (or whole thread).

    When threadId is provided, returns all active commitments across every
    message in the thread (so a thread with replies surfaces tasks from each
    email, not just the latest). Falls back to single-message filtering when
    threadId is absent.

    Filters: status=detected, not accepted/dismissed/expired.
    Reuses _normalize_message_id for decimal→hex conversion (same format for
    Gmail message and thread IDs).

    `includeCounterparty=true` (set by the Chrome extension) also surfaces
    counterparty_commitment rows (things the user is waiting on) so the sidebar
    can render the "WAITING ON…" cards alongside the user's own commitments.
    """
    hex_message_id = _normalize_message_id(messageId)
    hex_thread_id = _resolve_thread_id(db, current_user.id, hex_message_id, threadId)

    base = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.dismissedAt.is_(None),
        Commitment.expiredAt.is_(None),
        # Gate-hidden WOOs (Gate B "dependency", Gate C "ownership") stay off the sidebar;
        # they are listed + restorable on the suppressed-WOO review path.
        Commitment.suppressedByGate.is_(None),
    )

    # Spec §2.3: by default only user_commitment flows to the user's sidebar.
    # context_event and deferred_intent rows belong on the /pending-blockers surface.
    # The extension opts into counterparty_commitment via includeCounterparty, and
    # also keeps ACCEPTED (pending) user commitments visible so the "on your Togi
    # dashboard" card persists across reloads.
    if settings.ENABLE_COMPOSITION_V22 and includeCounterparty:
        # Recently-completed user commitments stay visible (as "completed") in the
        # current email's § Your Commitments after navigating back; older ones drop off.
        recent_completed_cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.UNDO_WINDOW_HOURS)
        _scope = (
            Commitment.sourceThreadId == hex_thread_id if hex_thread_id
            else Commitment.sourceId == hex_message_id
        )
        # Gate for AUTO-DETECTED "waiting on others": the unprompted accept/decline
        # suggestion surfaces only once the user has COMPLETED a user commitment in THIS
        # thread (finish your part, then wait on them). Manually-added / accepted WOOs
        # (status=pending) bypass this gate below and always show.
        thread_has_completed = db.query(Commitment.id).filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.status == CommitmentStatus.completed,
            _scope,
        ).first() is not None
        _user_clause = and_(
            Commitment.outputClass == OutputClass.user_commitment,
            or_(
                Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
                and_(
                    Commitment.status == CommitmentStatus.completed,
                    Commitment.completedAt.isnot(None),
                    Commitment.completedAt >= recent_completed_cutoff,
                ),
            ),
        )
        # Pending counterparty commitments (manually-added via the WOO dialog, or
        # accepted detected WOOs) are an explicit user action — ALWAYS surface them,
        # even before a user commitment in the thread is completed. Only auto-detected
        # (detected) WOOs stay gated behind thread_has_completed.
        _cp_clauses = [and_(
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status == CommitmentStatus.pending,
        )]
        # WOOs detected from the user's OWN sent email (outbound delegation:
        # scan_outbound_for_delegation persists them with sourceSender = the user).
        # Sending the delegation IS the user's part, so the "finish your part first"
        # gate below does not apply — without this they never surfaced on a fresh
        # outbound thread (no user commitment there to complete).
        from app.auth import user_email_addresses  # primary + send-as aliases
        _own_addresses = user_email_addresses(current_user, db)
        if _own_addresses:
            _cp_clauses.append(and_(
                Commitment.outputClass == OutputClass.counterparty_commitment,
                Commitment.status == CommitmentStatus.detected,
                func.lower(Commitment.sourceSender).in_(sorted(_own_addresses)),
            ))
        if thread_has_completed:
            # detected = unprompted accept/decline prompt; surfaced once the user has
            # completed their part. Recently auto-closed WOOs surface via
            # /counterparty-closure/pending as the "fulfilled" card — NOT here.
            _cp_clauses.append(and_(
                Commitment.outputClass == OutputClass.counterparty_commitment,
                Commitment.status == CommitmentStatus.detected,
            ))
        # Rollout 06: a detected card the user re-homed through the who-strip (hand-off
        # before accepting) is an explicit user action — never hidden by the gate.
        _cp_clauses.append(and_(
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status == CommitmentStatus.detected,
            Commitment.flags.contains(["user_reclassified"]),
        ))
        base = base.filter(or_(_user_clause, *_cp_clauses))
    elif settings.ENABLE_COMPOSITION_V22:
        base = base.filter(
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
        )
    else:
        base = base.filter(
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
        )

    if hex_thread_id:
        base = base.filter(Commitment.sourceThreadId == hex_thread_id)
    else:
        base = base.filter(Commitment.sourceId == hex_message_id)

    commitments = base.order_by(
        Commitment.createdAt.desc(),
    ).all()

    logger.info(
        "Contextual commitments fetched",
        user_id=str(current_user.id),
        message_id=messageId,
        hex_message_id=hex_message_id,
        thread_id=threadId,
        hex_thread_id=hex_thread_id,
        scope="thread" if hex_thread_id else "message",
        include_counterparty=includeCounterparty,
        commitment_count=len(commitments),
    )

    # Batch joins (deal, linked Task, agenda rank, project, closing email's thread —
    # and the rollout-06 extras) live in to_display_list.
    return to_display_list(db, current_user, commitments)


@router.get("/contextual-commitments", response_model=List[CommitmentDisplayResponse])
@limiter.limit(GMAIL_API_LIMIT)
async def get_contextual_commitments(
    request: Request,
    messageId: str,
    threadId: Optional[str] = None,
    includeCounterparty: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Route wrapper — logic lives in _contextual_commitments_payload, shared
    with GET /thread-context (rollout 05 P3)."""
    return _contextual_commitments_payload(db, current_user, messageId, threadId, includeCounterparty)


def _normalize_message_id(message_id: str) -> str:
    """Convert Gmail contextual ID (decimal, possibly prefixed) to internal hex format.

    Thin wrapper over the shared app.utils.normalize_gmail_id, kept for the existing
    call sites in this module.
    """
    return normalize_gmail_id(message_id)


_HEX_ID = re.compile(r"[0-9a-f]+")


def _resolve_thread_id(db: Session, user_id: UUID, hex_message_id: str, thread_id: Optional[str]) -> Optional[str]:
    """Hex thread id for a sidebar request, or None (callers then scope by message).

    Gmail's DOM hands 'thread-f:<decimal>' for received threads (converts to the API's hex
    id) but 'thread-a:r<n>' for threads the USER started, which has no relation to the hex
    id we store. For those, look the thread up from the message the scan already recorded.
    """
    if not thread_id:
        return None
    hex_thread_id = _normalize_message_id(thread_id)
    if _HEX_ID.fullmatch(hex_thread_id):
        return hex_thread_id
    row = db.query(EmailProcessed.threadId).filter(
        EmailProcessed.userId == user_id,
        EmailProcessed.emailId == hex_message_id,
    ).first()
    return row[0] if row and row[0] else None


# Terminal event types that resolve a completion_confirm_prompted event.
# Once any of these exists for the same commitment (with the same artifact_id
# in its payload, or unconditionally for completion_undo / completion_*_closed),
# the prompt is no longer pending.
_PROMPT_RESOLVING_EVENTS = {
    CommitmentEventType.completion_confirm_accepted,
    CommitmentEventType.completion_confirm_dismissed,
    CommitmentEventType.completion_confirm_expired,
    CommitmentEventType.completion_auto_closed,
    CommitmentEventType.completion_manual,
    CommitmentEventType.completion_undo,
}


def _pending_completion_prompts(
    db: Session,
    user_id: UUID,
    hex_message_id: str,
    hex_thread_id: Optional[str],
    all_threads: bool = False,
) -> List[CompletionPromptResponse]:
    """Resolve pending Ch2/Ch3 confirm prompts for a message/thread. A prompt is
    pending when its commitment is still open and no terminal event has resolved it
    since the prompt. Shared by /completion-prompts, /reply-followup, and /pending-actions.
    Pass an empty hex_message_id to match purely on thread; pass all_threads=True to
    return every pending prompt for the user (used by the user-wide feed)."""
    cutoff = datetime.now(timezone.utc) - timedelta(
        days=settings.COMPLETION_PROMPT_EXPIRY_DAYS + 1,
    )
    prompt_events = (
        db.query(CommitmentEventLog)
        .filter(
            CommitmentEventLog.userId == user_id,
            CommitmentEventLog.eventType.in_([
                CommitmentEventType.completion_confirm_prompted,
                CommitmentEventType.completion_partial_prompted,
            ]),
            CommitmentEventLog.createdAt >= cutoff,
        )
        .order_by(CommitmentEventLog.createdAt.desc())
        .all()
    )
    if not prompt_events:
        return []

    # Filter to prompts matching this message / thread whose payload.surfaced is True.
    candidates = []
    for ev in prompt_events:
        payload = ev.payload or {}
        if not payload.get("surfaced", False):
            continue
        if not all_threads and payload.get("artifact_id") != hex_message_id and (
            not hex_thread_id or payload.get("thread_id") != hex_thread_id
        ):
            continue
        candidates.append(ev)
    if not candidates:
        return []

    commitment_ids = {ev.commitmentId for ev in candidates if ev.commitmentId}
    resolving = (
        db.query(CommitmentEventLog)
        .filter(
            CommitmentEventLog.userId == user_id,
            CommitmentEventLog.commitmentId.in_(commitment_ids),
            CommitmentEventLog.eventType.in_(_PROMPT_RESOLVING_EVENTS),
        )
        .all()
    )
    latest_resolving: dict = {}
    for ev in resolving:
        prev = latest_resolving.get(ev.commitmentId)
        if prev is None or ev.createdAt > prev:
            latest_resolving[ev.commitmentId] = ev.createdAt

    commitments_by_id = {
        c.id: c for c in db.query(Commitment).filter(
            Commitment.id.in_(commitment_ids),
            Commitment.userId == user_id,
        ).all()
    }

    viewed = (
        db.query(CommitmentEventLog)
        .filter(
            CommitmentEventLog.userId == user_id,
            CommitmentEventLog.commitmentId.in_(commitment_ids),
            CommitmentEventLog.eventType == CommitmentEventType.completion_confirm_viewed,
        )
        .all()
    )
    first_viewed_by_id: dict = {}
    for ev in viewed:
        prev = first_viewed_by_id.get(ev.commitmentId)
        if prev is None or ev.createdAt < prev:
            first_viewed_by_id[ev.commitmentId] = ev.createdAt

    seen_commitments: set = set()
    response: List[CompletionPromptResponse] = []
    for ev in candidates:
        if ev.commitmentId is None or ev.commitmentId in seen_commitments:
            continue
        commitment = commitments_by_id.get(ev.commitmentId)
        if commitment is None:
            continue
        resolved_at = latest_resolving.get(ev.commitmentId)
        if resolved_at is not None and resolved_at >= ev.createdAt:
            continue
        if commitment.status == CommitmentStatus.completed:
            continue
        payload = ev.payload or {}
        seen_commitments.add(ev.commitmentId)
        response.append(CompletionPromptResponse(
            eventId=ev.id,
            commitmentId=ev.commitmentId,
            commitmentTitle=commitment.title or (commitment.description or "")[:80],
            commitmentDescription=commitment.description or "",
            channel=payload.get("channel", "unknown"),
            confidence=float(payload.get("confidence") or 0.0),
            coverage=payload.get("coverage"),
            reasoning=payload.get("reasoning"),
            artifactId=payload.get("artifact_id"),
            threadId=payload.get("thread_id"),
            createdAt=ev.createdAt,
            firstViewedAt=first_viewed_by_id.get(ev.commitmentId),
            commitmentSourceThreadId=commitment.sourceThreadId,
            commitmentSourceSubject=commitment.sourceRef,
            commitmentCreatedAt=commitment.createdAt,
            isParentAccepted=commitment.acceptedAt is not None,
            senderRole=payload.get("sender_role"),
            completedBy=payload.get("sender") if payload.get("sender_role") == "third_party" else None,
            closureReason=payload.get("closure_reason"),
        ))
    return response


@router.get("/completion-prompts", response_model=List[CompletionPromptResponse])
@limiter.limit(GMAIL_API_LIMIT)
async def get_completion_prompts(
    request: Request,
    messageId: str,
    threadId: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return pending Ch2/Ch3 confirm prompts attached to a Gmail message/thread.

    A prompt is "pending" when its parent commitment is still open AND no
    terminal event (accepted, dismissed, expired, undone, or full closure)
    has been written since the prompt itself.

    Sidebar fetches this alongside /contextual-commitments and renders a
    ConfirmCompletionCard above the suggestion list.
    """
    hex_message_id = _normalize_message_id(messageId)
    hex_thread_id = _resolve_thread_id(db, current_user.id, hex_message_id, threadId)
    response = _pending_completion_prompts(
        db, current_user.id, hex_message_id, hex_thread_id,
    )
    logger.info(
        "completion_prompts_fetched",
        user_id=str(current_user.id),
        message_id=messageId,
        prompt_count=len(response),
    )
    return response


@router.get("/completion-prompts-all", response_model=List[CompletionPromptResponse])
@limiter.limit(GMAIL_API_LIMIT)
async def get_all_completion_prompts(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every pending Ch2/Ch3 confirm prompt for the user, flat + cross-thread.

    Powers the web dashboard, which attaches each prompt to its task card
    (keyed by commitmentId) rather than showing standalone 'alien' items."""
    response = _pending_completion_prompts(
        db, current_user.id, "", None, all_threads=True,
    )
    logger.info(
        "completion_prompts_all_fetched",
        user_id=str(current_user.id),
        prompt_count=len(response),
    )
    return response


@router.get("/reply-followup", response_model=ReplyFollowupResponse)
@limiter.limit(GMAIL_API_LIMIT)
async def reply_followup(
    request: Request,
    threadId: str,
    since: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Post-reply poll for the extension's persistent results tray.

    After a user replies in a thread, surface (a) pending Ch2/Ch3 confirm prompts,
    (b) user commitments auto-closed via an email channel since `since` (high-confidence
    — no prompt is written for these), and (c) counterparty commitments to wait on.
    Thread-scoped so it keeps working after the user navigates away from the email.
    """
    hex_thread_id = _normalize_message_id(threadId)

    # `since` lower-bounds auto-completions to this reply's window. Default: last 10 min.
    since_dt: Optional[datetime] = None
    if since:
        try:
            since_dt = datetime.fromisoformat(since.replace("Z", "+00:00"))
        except ValueError:
            since_dt = None
    if since_dt is None:
        since_dt = datetime.now(timezone.utc) - timedelta(minutes=10)
    if since_dt.tzinfo is None:
        since_dt = since_dt.replace(tzinfo=timezone.utc)

    # (a) Pending confirm prompts — match purely on thread (empty message id).
    confirm_prompts = _pending_completion_prompts(db, current_user.id, "", hex_thread_id)

    # (b) High-confidence auto-closes in this thread since the reply.
    auto_completed = (
        db.query(Commitment)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.status == CommitmentStatus.completed,
            Commitment.sourceThreadId == hex_thread_id,
            Commitment.closureChannel.in_(["outbound_match", "inbound_implicit"]),
            Commitment.completedAt.isnot(None),
            Commitment.completedAt >= since_dt,
        )
        .order_by(Commitment.completedAt.desc())
        .all()
    )

    # (c) Counterparty commitments to wait on (detected, not acted on) in this thread.
    counterparty = (
        db.query(Commitment)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
            Commitment.sourceThreadId == hex_thread_id,
        )
        .order_by(Commitment.createdAt.desc())
        .all()
    )

    # `processed` = the reply has been scanned by the sent-email pass. EmailProcessed
    # has no threadId, but the user's latest sent email after `since` is reliably this
    # reply — so a sent row newer than `since` means "we've looked at your reply". Lets
    # the tray show a terminal "nothing to confirm" instead of spinning when empty.
    processed = (
        db.query(EmailProcessed.id)
        .filter(
            EmailProcessed.userId == current_user.id,
            EmailProcessed.kind == "sent",
            EmailProcessed.processedAt >= since_dt,
        )
        .first()
        is not None
    )

    logger.info(
        "reply_followup_fetched",
        user_id=str(current_user.id),
        thread_id=threadId,
        hex_thread_id=hex_thread_id,
        processed=processed,
        prompts=len(confirm_prompts),
        auto_completed=len(auto_completed),
        counterparty=len(counterparty),
    )

    return ReplyFollowupResponse(
        processed=processed,
        confirmPrompts=confirm_prompts,
        autoCompleted=to_display_list(db, current_user, auto_completed),
        counterparty=to_display_list(db, current_user, counterparty),
    )


def _pending_actions_payload(db: Session, current_user: User) -> PendingActionsResponse:
    """User-wide list of threads with outstanding USER actions, grouped by thread.

    Powers the extension's bottom 'needs your attention' feed (persists across reload —
    the server is the source of truth). Combines: pending Ch2/Ch3 completion confirm
    prompts, detected counterparty waiting-ons (accept/decline), and recently
    auto-completed commitments (still within the Undo window).
    """
    prompts = _pending_completion_prompts(db, current_user.id, "", None, all_threads=True)

    # Gate: a thread's waiting-ons only surface once the user has COMPLETED a user
    # commitment in that thread (matches the per-email § WOO gate).
    completed_threads = {
        tid for (tid,) in db.query(Commitment.sourceThreadId)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.status == CommitmentStatus.completed,
            Commitment.sourceThreadId.isnot(None),
        ).distinct().all()
    }
    woos = (
        db.query(Commitment)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
            Commitment.suppressedByGate.is_(None),  # gate-hidden WOOs never surface here
            Commitment.sourceThreadId.in_(completed_threads),
        )
        .order_by(Commitment.createdAt.desc())
        .all()
    ) if completed_threads else []

    undo_cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.UNDO_WINDOW_HOURS)
    auto = (
        db.query(Commitment)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.status == CommitmentStatus.completed,
            Commitment.closureChannel.in_(["outbound_match", "inbound_implicit"]),
            Commitment.completedAt.isnot(None),
            Commitment.completedAt >= undo_cutoff,
        )
        .order_by(Commitment.completedAt.desc())
        .all()
    )

    # Due reminders (in-app) — commitments whose reminder time has passed and that are
    # still open. Surfaced in NEEDS YOUR ATTENTION; the client acks them locally.
    due_reminders = (
        db.query(Commitment)
        .filter(
            Commitment.userId == current_user.id,
            Commitment.reminderDate.isnot(None),
            Commitment.reminderDate <= datetime.now(timezone.utc),
            Commitment.status.notin_([CommitmentStatus.completed, CommitmentStatus.dismissed]),
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
        )
        .order_by(Commitment.reminderDate.desc())
        .all()
    )

    woo_display = to_display_list(db, current_user, woos)
    auto_display = to_display_list(db, current_user, auto)
    reminder_display = to_display_list(db, current_user, due_reminders)

    # Group all three buckets by threadId.
    by_thread: dict = {}

    def _bucket(tid: Optional[str]) -> dict:
        key = tid or "__none__"
        b = by_thread.get(key)
        if b is None:
            b = {"completionPrompts": [], "openWOOs": [], "autoCompleted": [], "reminders": []}
            by_thread[key] = b
        return b

    for p in prompts:
        _bucket(p.threadId)["completionPrompts"].append(p)
    for w in woo_display:
        _bucket(w.sourceThreadId)["openWOOs"].append(w)
    for a in auto_display:
        _bucket(a.sourceThreadId)["autoCompleted"].append(a)
    for r in reminder_display:
        _bucket(r.sourceThreadId)["reminders"].append(r)

    threads = [
        PendingThread(
            threadId=("" if key == "__none__" else key),
            subject=next(
                (c.sourceRef for c in (b["openWOOs"] + b["autoCompleted"] + b["reminders"]) if c.sourceRef),
                None,
            ),
            completionPrompts=b["completionPrompts"],
            openWOOs=b["openWOOs"],
            autoCompleted=b["autoCompleted"],
            reminders=b["reminders"],
        )
        for key, b in by_thread.items()
    ]

    logger.info(
        "pending_actions_fetched",
        user_id=str(current_user.id),
        threads=len(threads),
        prompts=len(prompts),
        woos=len(woo_display),
        auto=len(auto_display),
    )
    return PendingActionsResponse(threads=threads)


@router.get("/pending-actions", response_model=PendingActionsResponse)
@limiter.limit(GMAIL_API_LIMIT)
async def pending_actions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Route wrapper — logic lives in _pending_actions_payload, shared with
    GET /thread-context (rollout 05 P3)."""
    return _pending_actions_payload(db, current_user)


@router.get("/thread-context")
@limiter.limit(GMAIL_API_LIMIT)
async def get_thread_context(
    request: Request,
    messageId: str,
    threadId: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Everything the extension sidebar fetches on a thread open, in ONE
    round-trip (rollout 05 P3): contextual commitments (counterparty included),
    completion prompts, pending closures, pending follow-up drafts, and the
    user-wide pending-actions feed — one auth lookup instead of five.

    Aggregation only for now; the Redis read-through cache from rollout 04
    Phase 3 slots in here when that lands, with no client change.
    """
    # Local imports: the payload helpers live in their route modules; importing
    # here avoids any module-level import cycle.
    from app.routes.counterparty_closure import pending_closures_payload
    from app.routes.counterparty_followup import pending_drafts_payload

    hex_message_id = _normalize_message_id(messageId)
    hex_thread_id = _resolve_thread_id(db, current_user.id, hex_message_id, threadId)
    # The closure helper normalizes a raw id itself; hand it the resolved hex id only when
    # the raw one could not be converted (a user-started 'thread-a:' thread).
    closure_thread_id = hex_thread_id if threadId and hex_thread_id != _normalize_message_id(threadId) else threadId
    payload = {
        "commitments": _contextual_commitments_payload(
            db, current_user, messageId, threadId, includeCounterparty=True
        ),
        "completionPrompts": _pending_completion_prompts(
            db, current_user.id, hex_message_id, hex_thread_id
        ),
        # Same raw thread_id semantics as the standalone endpoints: closure
        # normalizes internally; follow-up drafts store/match the raw id.
        "pendingClosures": pending_closures_payload(db, current_user, thread_id=closure_thread_id),
        "pendingFollowupDrafts": pending_drafts_payload(db, current_user, thread_id=threadId),
        "pendingActions": _pending_actions_payload(db, current_user),
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }
    if settings.ENABLE_DETECTION_STATUS:
        # Rollout 06: "Checking…" strip. Omitted entirely while the flag is off so
        # the payload stays identical for older clients.
        payload["detection"] = {"status": _detection_status(current_user.id, hex_thread_id, hex_message_id)}
    return payload


def _detection_status(user_id, hex_thread_id: Optional[str], hex_message_id: str) -> str:
    """'running' while the scan worker holds the thread's marker or a re-detect of
    the open message is pending; otherwise 'idle'."""
    if is_detecting(user_id, hex_thread_id):
        return "running"
    state = _get_redetect_status(str(user_id), hex_message_id) or {}
    return "running" if state.get("status") == "pending" else "idle"


@router.get("/detection-status")
@limiter.limit("120/minute")
async def get_detection_status(
    request: Request,
    messageId: str,
    threadId: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Rollout 06: is Togi working on this thread right now? Two Redis reads, plus one
    indexed EmailProcessed lookup only for user-started threads (`thread-a:` ids have no
    hex form), so the sidebar can poll it every few seconds while the strip is up
    instead of re-fetching the whole thread-context. 404 while ENABLE_DETECTION_STATUS
    is off."""
    if not settings.ENABLE_DETECTION_STATUS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    hex_message_id = _normalize_message_id(messageId)
    hex_thread_id = _resolve_thread_id(db, current_user.id, hex_message_id, threadId)
    return {
        "status": _detection_status(current_user.id, hex_thread_id, hex_message_id),
        "messageId": hex_message_id,
        "threadId": hex_thread_id,
    }


# ============================================================================
# Re-detect async state: Redis-backed per-user-per-message status keys.
# Lets the re-detect HTTP request return 202 immediately while the scan runs
# in the background, and the extension polls /redetect-status until done.
# ============================================================================

_REDETECT_STATUS_TTL_SECONDS = 15 * 60  # 15 min — if a task hangs, state auto-expires


def _redetect_status_key(user_id: str, hex_id: str) -> str:
    return f"togi:redetect:{user_id}:{hex_id}"


def _set_redetect_status(user_id: str, hex_id: str, payload: dict) -> None:
    try:
        r = get_redis()
        payload = {**payload, "updatedAt": datetime.now(timezone.utc).isoformat()}
        r.set(_redetect_status_key(user_id, hex_id), json.dumps(payload), ex=_REDETECT_STATUS_TTL_SECONDS)
    except Exception as e:
        logger.warning("redetect_status_write_failed", error=str(e), user_id=user_id, hex_id=hex_id)


def _get_redetect_status(user_id: str, hex_id: str) -> Optional[dict]:
    try:
        r = get_redis()
        raw = r.get(_redetect_status_key(user_id, hex_id))
        if not raw:
            return None
        return json.loads(raw)
    except Exception as e:
        logger.warning("redetect_status_read_failed", error=str(e), user_id=user_id, hex_id=hex_id)
        return None


async def _run_redetect_pipeline(user_id: str, hex_id: str, message_id: str) -> None:
    """Background task: delete old state, run scan for a single message,
    emit completion event. Owns its own DB session."""
    db = SessionLocal()
    try:
        _set_redetect_status(user_id, hex_id, {"status": "pending", "messageId": hex_id})

        # Drop any existing EmailProcessed row so the scan can insert fresh.
        existing = (
            db.query(EmailProcessed)
            .filter(
                EmailProcessed.emailId == hex_id,
                EmailProcessed.userId == user_id,
            )
            .first()
        )
        if existing:
            db.delete(existing)

        # Drop active suggestions (keep accepted ones — they may have become tasks).
        db.query(AISuggestion).filter(
            AISuggestion.userId == user_id,
            AISuggestion.sourceId == hex_id,
            AISuggestion.acceptedAt.is_(None),
        ).delete(synchronize_session=False)

        # Soft-dismiss any active commitments for this message so the rescan can
        # produce fresh ones. Keep accepted/dismissed/expired commitments intact.
        active_commitments = db.query(Commitment).filter(
            Commitment.userId == user_id,
            Commitment.sourceId == hex_id,
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
            Commitment.dismissedAt.is_(None),
        ).all()
        for c in active_commitments:
            c.status = CommitmentStatus.dismissed
            c.dismissedAt = datetime.now(timezone.utc)
            c.expiryReason = "manual_redetect"

        db.commit()

        logger.info(
            "Re-detect: starting pipeline (async)",
            user_id=user_id,
            message_id=message_id,
            hex_id=hex_id,
        )

        await scan_emails_for_user(user_id, db, target_message_id=hex_id)

        suggestion_count = (
            db.query(AISuggestion)
            .filter(
                AISuggestion.userId == user_id,
                AISuggestion.sourceId == hex_id,
                AISuggestion.dismissedAt.is_(None),
                AISuggestion.acceptedAt.is_(None),
            )
            .count()
        )

        commitment_count = (
            db.query(Commitment)
            .filter(
                Commitment.userId == user_id,
                Commitment.sourceId == hex_id,
                Commitment.status == CommitmentStatus.detected,
                Commitment.acceptedAt.is_(None),
                Commitment.dismissedAt.is_(None),
                Commitment.expiredAt.is_(None),
            )
            .count()
        )

        _set_redetect_status(user_id, hex_id, {
            "status": "done",
            "messageId": hex_id,
            "suggestionCount": suggestion_count,
            "commitmentCount": commitment_count,
        })

        await emit_to_user(
            user_id,
            SUGGESTIONS_REDETECTED,
            {"messageId": hex_id, "suggestionCount": suggestion_count},
        )
        await emit_to_user(
            user_id,
            COMMITMENTS_REDETECTED,
            {"messageId": hex_id, "commitmentCount": commitment_count},
        )

        logger.info(
            "Re-detect: pipeline complete (async)",
            user_id=user_id,
            message_id=message_id,
            suggestion_count=suggestion_count,
            commitment_count=commitment_count,
        )
    except Exception as e:
        logger.error(
            "Re-detect: pipeline failed (async)",
            user_id=user_id,
            message_id=message_id,
            error=str(e),
        )
        _set_redetect_status(user_id, hex_id, {
            "status": "failed",
            "messageId": hex_id,
            "error": str(e)[:200],
        })
    finally:
        db.close()


class RedetectStatusResponse(BaseModel):
    status: str  # "idle" | "pending" | "done" | "failed"
    messageId: Optional[str] = None
    suggestionCount: Optional[int] = None
    commitmentCount: Optional[int] = None
    error: Optional[str] = None
    updatedAt: Optional[str] = None


@router.post(
    "/messages/{message_id}/re-detect",
    response_model=RedetectStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@limiter.limit("10/minute")
async def re_detect_message(
    request: Request,
    message_id: str,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
):
    """Enqueue a re-detect for a single Gmail message and return immediately (202).

    The scan runs as a FastAPI BackgroundTask (same process, after the response
    is sent). Clients should poll GET /messages/{id}/redetect-status to learn
    when the pipeline completes — or listen for the Socket.IO `SUGGESTIONS_REDETECTED`
    event which is emitted on completion.
    """
    hex_id = _normalize_message_id(message_id)
    user_id = str(current_user.id)

    # Mark pending right away so a GET /redetect-status immediately after the
    # POST returns "pending" rather than "idle".
    _set_redetect_status(user_id, hex_id, {"status": "pending", "messageId": hex_id})

    background_tasks.add_task(_run_redetect_pipeline, user_id, hex_id, message_id)

    logger.info(
        "Re-detect: enqueued background task",
        user_id=user_id,
        message_id=message_id,
        hex_id=hex_id,
    )

    return RedetectStatusResponse(status="pending", messageId=hex_id)


@router.get(
    "/messages/{message_id}/redetect-status",
    response_model=RedetectStatusResponse,
)
@limiter.limit("120/minute")
async def get_redetect_status(
    request: Request,
    message_id: str,
    current_user: User = Depends(get_current_user),
):
    """Return the current re-detect status for a message (for polling)."""
    hex_id = _normalize_message_id(message_id)
    user_id = str(current_user.id)

    state = _get_redetect_status(user_id, hex_id)
    if not state:
        return RedetectStatusResponse(status="idle", messageId=hex_id)

    return RedetectStatusResponse(
        status=state.get("status", "idle"),
        messageId=hex_id,
        suggestionCount=state.get("suggestionCount"),
        commitmentCount=state.get("commitmentCount"),
        error=state.get("error"),
        updatedAt=state.get("updatedAt"),
    )


class ThreadMessageSummary(BaseModel):
    """Lightweight per-message row for the re-detect / completion / manual-WOO pickers."""
    id: str
    senderName: str
    senderEmail: str
    subject: str
    snippet: str
    receivedAt: datetime
    # First To: recipient + whether the current user sent it — lets the manual
    # waiting-on picker prefill "who" with the recipient on your own sent mail.
    toName: str = ""
    toEmail: str = ""
    isFromUser: bool = False


@router.get(
    "/threads/{thread_id}/messages",
    response_model=List[ThreadMessageSummary],
)
@limiter.limit("30/minute")
async def list_thread_messages(
    request: Request,
    thread_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List messages in a Gmail thread with metadata only (no body).

    Used by the chrome extension's re-detect picker so the user can choose
    which messages in a thread to re-run detection on. Uses Gmail API
    format=metadata for a much cheaper call than the full-thread endpoint.
    """
    if not current_user.googleAccessToken:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Gmail not connected",
        )
    try:
        rows = await list_thread_message_summaries(current_user, thread_id, db)
    except Exception as e:
        err = str(e)
        if "not connected" in err or "re-authenticate" in err:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=err)
        logger.error(
            "Failed to list thread messages",
            user_id=str(current_user.id),
            thread_id=thread_id,
            error=err,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not fetch thread from Gmail",
        )
    return [
        ThreadMessageSummary(
            id=r["id"],
            senderName=r["sender_name"],
            senderEmail=r["sender_email"],
            subject=r["subject"],
            snippet=r["snippet"],
            receivedAt=r["received_at"],
            toName=r.get("to_name", ""),
            toEmail=r.get("to_email", ""),
            isFromUser=bool(r.get("is_from_user", False)),
        )
        for r in rows
    ]


@router.get("/threads/{thread_id}", response_model=EmailThreadResponse)
@limiter.limit("30/minute")
async def get_gmail_thread(
    request: Request,
    thread_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Fetch a full Gmail thread (all messages with bodies) for the current user."""
    if not current_user.googleAccessToken:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Gmail not connected",
        )
    try:
        thread = await get_thread_for_user(current_user, thread_id, db)
    except Exception as e:
        err = str(e)
        if "not connected" in err or "re-authenticate" in err:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=err)
        logger.error(
            "Failed to fetch Gmail thread",
            user_id=str(current_user.id),
            thread_id=thread_id,
            error=err,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not fetch thread from Gmail",
        )
    return thread
