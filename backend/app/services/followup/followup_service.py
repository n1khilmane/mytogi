"""Follow-up state transitions (Spec 5) — sync helpers reused by the API + beats.

Covers: compose→awaiting_mark_sent, the mark-sent seal (with the 3/5/7 cadence reset),
mark-sent timeout, supersession, manual-follow-up, failed-follow-up, snooze, and reject.
All flush-only; the caller owns the transaction.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import List, Optional
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    FollowupDraft,
    FollowupDraftStatus,
    OutputClass,
)
from app.services.detection.inferred_dates import add_business_days, utc_now

logger = structlog.get_logger()

ACTIVE_DRAFT_STATUSES = [
    FollowupDraftStatus.generating.value,
    FollowupDraftStatus.ready.value,
    FollowupDraftStatus.awaiting_mark_sent.value,
]


def _to_gate(d) -> datetime:
    """A date → aware UTC midnight datetime (a 'do not draft before' gate)."""
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def reset_window_for(prior_count_after_increment: int) -> int:
    """Business-day reset after the Nth send: [3,5,7][min(N-1,2)] (Cadence Independence)."""
    windows = settings.FOLLOWUP_RESET_BUSINESS_DAYS
    idx = min(max(prior_count_after_increment - 1, 0), len(windows) - 1)
    return windows[idx]


def active_drafts_query(db: Session, user_id):
    """Drafts the user can act on: ready / awaiting_mark_sent AND the lead dependency still
    current. The seal sweep supersedes drafts whose deps closed, but only every 60 s and only
    when it runs cleanly — no read site may show "Draft ready" for a closed item meanwhile.
    Callers chain their own filters / ordering."""
    from sqlalchemy import and_, or_

    from app.services.intelligence.dependency_status import CURRENT_STATUSES
    return (
        db.query(FollowupDraft)
        # SEC-17: join the lead only if it belongs to the draft's owner (stored FK).
        .outerjoin(Commitment, and_(Commitment.id == FollowupDraft.leadCommitmentId,
                                    Commitment.userId == FollowupDraft.userId))
        .filter(
            FollowupDraft.userId == user_id,
            FollowupDraft.status.in_([FollowupDraftStatus.ready, FollowupDraftStatus.awaiting_mark_sent]),
            # hidden only when the lead is known and no longer current (a lead-less draft stays)
            or_(Commitment.id.is_(None), Commitment.status.in_(list(CURRENT_STATUSES))),
        )
    )


def load_deps(db: Session, draft: FollowupDraft) -> List[Commitment]:
    ids = []
    for x in (draft.dependencyIds or []):
        try:
            ids.append(UUID(str(x)))
        except (ValueError, TypeError):
            continue
    if not ids:
        return []
    # SEC-17: dependencyIds is a stored JSON list; only the draft owner's commitments count.
    return db.query(Commitment).filter(Commitment.id.in_(ids), Commitment.userId == draft.userId).all()


def mark_awaiting_sent(db: Session, *, draft: FollowupDraft, gmail_draft_id: Optional[str],
                       now: Optional[datetime] = None) -> FollowupDraft:
    """After the Gmail draft is created (compose), enter awaiting_mark_sent with a timeout."""
    now = now or utc_now()
    draft.gmailDraftId = gmail_draft_id
    draft.status = FollowupDraftStatus.awaiting_mark_sent
    draft.markSentDeadline = now + timedelta(hours=settings.UNDO_WINDOW_HOURS)
    db.flush()
    return draft


def seal_sent(db: Session, *, draft: FollowupDraft, now: Optional[datetime] = None,
              via: str = "auto") -> FollowupDraft:
    """Mark a follow-up sent: advance the draft, and for each bundled dep bump
    priorFollowUpCount, set the 3/5/7 nextFollowUpAt reset, emit follow_up_sent, and
    re-stale for a re-score. `via` = auto (outbound detected) | manual (user button)."""
    now = now or utc_now()
    if draft.status == FollowupDraftStatus.sent:
        return draft
    draft.status = FollowupDraftStatus.sent
    draft.sentAt = now

    for dep in load_deps(db, draft):
        new_count = (dep.priorFollowUpCount or 0) + 1
        dep.priorFollowUpCount = new_count
        dep.lastFollowUpSentAt = now
        reset_bd = reset_window_for(new_count)
        dep.nextFollowUpAt = _to_gate(add_business_days(now, reset_bd))
        db.add(CommitmentEventLog(
            commitmentId=dep.id, contextId=dep.primaryContextId, userId=dep.userId,
            eventType=CommitmentEventType.follow_up_sent, actor="system",
            payload={
                "draft_id": str(draft.id), "sent_via": via,
                "prior_follow_up_count": new_count, "reset_business_days": reset_bd,
                "next_follow_up_at": dep.nextFollowUpAt.isoformat(),
            },
        ))
    db.flush()
    return draft


def resolve_mark_sent_timeout(db: Session, *, draft: FollowupDraft, outbound_found: bool,
                              now: Optional[datetime] = None) -> FollowupDraft:
    """On markSentDeadline expiry: if an outbound was found → seal as sent (manual
    follow-up); otherwise revert to ready for the user to confirm."""
    if outbound_found:
        return seal_sent(db, draft=draft, now=now, via="manual")
    draft.status = FollowupDraftStatus.ready
    draft.markSentDeadline = None
    db.flush()
    return draft


def supersede_draft(db: Session, *, draft: FollowupDraft, reason: str,
                    now: Optional[datetime] = None) -> FollowupDraft:
    """Supersede an active draft (dependency_closed | date_pushed_later | regeneration)."""
    draft.status = FollowupDraftStatus.superseded
    draft.supersededReason = reason
    db.add(CommitmentEventLog(
        commitmentId=draft.leadCommitmentId, contextId=draft.contextId, userId=draft.userId,
        eventType=CommitmentEventType.follow_up_superseded, actor="system",
        payload={"draft_id": str(draft.id), "reason": reason},
    ))
    db.flush()
    return draft


def handle_manual_followup(db: Session, *, draft: FollowupDraft,
                           now: Optional[datetime] = None) -> FollowupDraft:
    """User sent their own follow-up on the thread while a draft was ready: auto-reject the
    draft, reset each dep's clock to +3bd, increment count, emit manual_follow_up_detected."""
    now = now or utc_now()
    draft.status = FollowupDraftStatus.rejected
    draft.rejectedReason = "user_followed_up_manually"
    for dep in load_deps(db, draft):
        new_count = (dep.priorFollowUpCount or 0) + 1
        dep.priorFollowUpCount = new_count
        dep.lastFollowUpSentAt = now
        dep.nextFollowUpAt = _to_gate(add_business_days(now, settings.FOLLOWUP_MANUAL_RESET_BUSINESS_DAYS))
        db.add(CommitmentEventLog(
            commitmentId=dep.id, contextId=dep.primaryContextId, userId=dep.userId,
            eventType=CommitmentEventType.manual_follow_up_detected, actor="system",
            payload={
                "draft_id": str(draft.id), "prior_follow_up_count": new_count,
                "reset_business_days": settings.FOLLOWUP_MANUAL_RESET_BUSINESS_DAYS,
                "dependency_clock_reset_to": dep.nextFollowUpAt.isoformat(),
            },
        ))
    db.flush()
    return draft


def detect_failed_followups(db: Session, *, user_id, now: Optional[datetime] = None) -> int:
    """Emit follow_up_failed for deps whose post-send reset window elapsed with no
    counterparty response (Spec 5). Increments failedNudgeCount (Spec 3 decay consumes it).
    Does NOT trigger an LLM re-score. Fires once per send cycle. Caller commits."""
    from app.models import CommitmentStatus, OutputClass
    from app.services.followup.thread_signals import counterparty_inbound_on_thread_since
    now = now or utc_now()
    deps = db.query(Commitment).filter(
        Commitment.userId == user_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.lastFollowUpSentAt.isnot(None),
        Commitment.nextFollowUpAt.isnot(None),
    ).all()

    fired = 0
    for dep in deps:
        nfa = _aware(dep.nextFollowUpAt)
        last = _aware(dep.lastFollowUpSentAt)
        if nfa is None or last is None or now < nfa:
            continue  # still in cooldown
        # Already emitted for this send cycle? (guard against re-firing every sweep)
        already = db.query(CommitmentEventLog.id).filter(
            CommitmentEventLog.commitmentId == dep.id,
            CommitmentEventLog.eventType == CommitmentEventType.follow_up_failed,
            CommitmentEventLog.createdAt >= last,
        ).first()
        if already:
            continue
        responded = counterparty_inbound_on_thread_since(
            db, user_id=user_id, thread_id=dep.sourceThreadId, since=last,
            counterparty=dep.counterpartyEmailOrDomain,
        )
        if responded is not None:
            continue  # counterparty engaged → not a failed nudge
        dep.failedNudgeCount = (dep.failedNudgeCount or 0) + 1
        db.add(CommitmentEventLog(
            commitmentId=dep.id, contextId=dep.primaryContextId, userId=dep.userId,
            eventType=CommitmentEventType.follow_up_failed, actor="system",
            payload={
                "reset_window_elapsed_at": nfa.isoformat(),
                "last_follow_up_sent_at": last.isoformat(),
                "failed_nudge_count": dep.failedNudgeCount,
            },
        ))
        fired += 1
    db.flush()
    return fired


def reconcile_draft(db: Session, *, draft: FollowupDraft, now: Optional[datetime] = None) -> Optional[str]:
    """Supersede an active draft when its deps closed or its date was pushed later.
    Returns the action taken (or None). Caller commits."""
    from app.models import Context
    from app.services.intelligence.dependency_status import is_current
    from app.services.intelligence.envisioned_timeline import compute_envisioned_timeline

    deps = load_deps(db, draft)
    current = [d for d in deps if is_current(d)]
    lead = next((d for d in deps if d.id == draft.leadCommitmentId), None)
    # The draft is written around its lead: once the lead is closed the text is stale even if a
    # bundled dep stays open — supersede, and the next trigger run drafts afresh for the rest.
    # Same rule as `active_drafts_query` (the read sites), so nothing is hidden-but-alive.
    if not current or (lead is not None and not is_current(lead)):
        supersede_draft(db, draft=draft, reason="dependency_closed", now=now)
        return "superseded_closed"

    # Date pushed later: a ready (pre-send) first-follow-up draft whose lead dep is no
    # longer overdue → the dependency isn't waiting anymore. Supersede.
    if draft.status == FollowupDraftStatus.ready:
        lead = current[0]
        if (lead.priorFollowUpCount or 0) == 0:
            ctx = db.query(Context).filter(
                Context.id == lead.primaryContextId, Context.userId == lead.userId,
            ).first()
            timeline = compute_envisioned_timeline(db, lead, ctx)
            if not (timeline.business_days_overdue and timeline.business_days_overdue > 0):
                supersede_draft(db, draft=draft, reason="date_pushed_later", now=now)
                return "superseded_date"
    return None


# ============================================================================
# Reject + cooldown/snooze (Spec 5 — Reject Behavior)
# ============================================================================

REJECT_REASONS = {
    "counterparty_responded", "followed_up_manually", "not_ready", "dependency_wrong", "other",
}


def _apply_cooldown(db: Session, *, draft: FollowupDraft, now: datetime, hours: int) -> None:
    """Silence follow-ups for `hours` by pushing each dep's nextFollowUpAt forward."""
    gate = now + timedelta(hours=hours)
    for dep in load_deps(db, draft):
        cur = _aware(dep.nextFollowUpAt)
        dep.nextFollowUpAt = max(gate, cur) if cur else gate


# ============================================================================
# WOO follow-up snooze (user postpones the nudge; auto-wakes on counterparty reply)
# ============================================================================

def _group_deps(db: Session, *, commitment: Commitment) -> List[Commitment]:
    """Open counterparty deps sharing this commitment's context + counterparty (the follow-up
    group — follow-ups already batch by counterparty on a context). Falls back to just the
    commitment when it has no context/counterparty key."""
    if commitment.primaryContextId is None or not commitment.counterpartyEmailOrDomain:
        return [commitment]
    return db.query(Commitment).filter(
        Commitment.userId == commitment.userId,
        Commitment.primaryContextId == commitment.primaryContextId,
        Commitment.counterpartyEmailOrDomain == commitment.counterpartyEmailOrDomain,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
    ).all()


def _active_drafts_for(db: Session, *, commitment: Commitment) -> List[FollowupDraft]:
    """Active follow-up drafts for this commitment's counterparty group on its context."""
    q = db.query(FollowupDraft).filter(
        FollowupDraft.userId == commitment.userId,
        FollowupDraft.status.in_([FollowupDraftStatus(s) for s in ACTIVE_DRAFT_STATUSES]),
    )
    if commitment.primaryContextId is not None:
        q = q.filter(FollowupDraft.contextId == commitment.primaryContextId)
    if commitment.counterpartyEmailOrDomain:
        q = q.filter(FollowupDraft.counterpartyEmailOrDomain == commitment.counterpartyEmailOrDomain)
    return q.all()


def snooze_followup_until(db: Session, *, commitment: Commitment, until: datetime,
                          actor: str, mode: str = "date") -> datetime:
    """Mute follow-up nudges on a WOO until `until`: push nextFollowUpAt for the counterparty
    group (dep_eligible then treats it as not-yet-due) and HOLD any active drafted follow-up so
    it drops out of "Follow up required". Keeps the WOO visible — does NOT touch snoozedUntil.
    Caller commits."""
    until = _aware(until)
    group = _group_deps(db, commitment=commitment)
    for dep in group:
        cur = _aware(dep.nextFollowUpAt)
        dep.nextFollowUpAt = max(until, cur) if cur else until
    held = 0
    for d in _active_drafts_for(db, commitment=commitment):
        d.status = FollowupDraftStatus.rejected
        d.rejectedReason = "not_ready"
        held += 1
    db.add(CommitmentEventLog(
        commitmentId=commitment.id, contextId=commitment.primaryContextId, userId=commitment.userId,
        eventType=CommitmentEventType.follow_up_snoozed, actor=actor,
        payload={"until": until.isoformat(), "mode": mode, "held_drafts": held, "group_size": len(group)},
    ))
    logger.info("follow_up_snoozed", commitment_id=str(commitment.id),
                until=until.isoformat(), mode=mode, held=held)
    return until


def wake_followup(db: Session, *, commitment: Commitment, actor: str, reason: str) -> datetime:
    """Clear a follow-up snooze so the cadence resumes — sets nextFollowUpAt=now for the group
    (immediately eligible per dep_eligible). Used by manual Unsnooze AND auto-wake on reply.
    Caller commits."""
    now = utc_now()
    for dep in _group_deps(db, commitment=commitment):
        dep.nextFollowUpAt = now
    db.add(CommitmentEventLog(
        commitmentId=commitment.id, contextId=commitment.primaryContextId, userId=commitment.userId,
        eventType=CommitmentEventType.follow_up_snooze_woke, actor=actor,
        payload={"reason": reason},
    ))
    logger.info("follow_up_snooze_woke", commitment_id=str(commitment.id), reason=reason)
    return now


def _emit_closure_correction(db: Session, *, draft: FollowupDraft, dep: Commitment, now: datetime) -> None:
    """follow_up_reject_closure_correction (Spec 4 calibration): classify the upstream
    miss — completion_detection_miss if a counterparty inbound exists on the thread since
    the dep was created, else out_of_system_fulfillment."""
    from app.services.followup.thread_signals import counterparty_inbound_on_thread_since
    since = _aware(dep.createdAt) or now
    responded = counterparty_inbound_on_thread_since(
        db, user_id=dep.userId, thread_id=dep.sourceThreadId, since=since,
        counterparty=dep.counterpartyEmailOrDomain,
    )
    failure = "completion_detection_miss" if responded is not None else "out_of_system_fulfillment"
    db.add(CommitmentEventLog(
        commitmentId=dep.id, contextId=dep.primaryContextId, userId=dep.userId,
        eventType=CommitmentEventType.follow_up_reject_closure_correction, actor="system",
        payload={"draft_id": str(draft.id), "suspected_failure_type": failure},
    ))


def reject_draft(db: Session, *, draft: FollowupDraft, reason: str, actor: str,
                 snooze_hours: Optional[int] = None, timing_or_draft: Optional[str] = None,
                 free_text: Optional[str] = None, now: Optional[datetime] = None) -> dict:
    """Apply a follow-up reject (Spec 5). Caller commits."""
    if reason not in REJECT_REASONS:
        raise ValueError(f"Unknown reject reason: {reason}")
    now = now or utc_now()

    # "I followed up manually" routes to manual-follow-up detection (its own reason/reset).
    if reason == "followed_up_manually":
        handle_manual_followup(db, draft=draft, now=now)
        return {"reason": reason, "status": draft.status.value}

    if reason == "counterparty_responded":
        from app.services.detection.counterparty_closure_service import close_user_marked_fulfilled
        from app.services.intelligence.dependency_status import is_current
        for dep in load_deps(db, draft):
            if is_current(dep):
                close_user_marked_fulfilled(db, record=dep, actor=actor)
            _emit_closure_correction(db, draft=draft, dep=dep, now=now)
    elif reason == "not_ready":
        hours = snooze_hours if snooze_hours in settings.FOLLOWUP_SNOOZE_HOURS else settings.FOLLOWUP_SNOOZE_HOURS[0]
        _apply_cooldown(db, draft=draft, now=now, hours=hours)
    else:  # dependency_wrong | other — silence for the reject cooldown; dep edits flow via Spec 2
        _apply_cooldown(db, draft=draft, now=now, hours=settings.FOLLOWUP_REJECT_COOLDOWN_HOURS)

    draft.status = FollowupDraftStatus.rejected
    draft.rejectedReason = reason
    if reason == "other":
        draft.rejectTimingOrDraft = timing_or_draft
        draft.rejectFreeText = (free_text or "")[:1000] or None
    db.add(CommitmentEventLog(
        commitmentId=draft.leadCommitmentId, contextId=draft.contextId, userId=draft.userId,
        eventType=CommitmentEventType.follow_up_rejected, actor=actor,
        payload={
            "draft_id": str(draft.id), "reason": reason,
            "timing_or_draft": timing_or_draft, "free_text": free_text or None,
        },
    ))
    db.flush()
    return {"reason": reason, "status": draft.status.value}
