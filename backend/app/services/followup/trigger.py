"""Follow-up trigger sweep (Spec 5 — Trigger, Pre-Draft Status Read, Staleness, Bundling).

`find_followup_candidates` returns the (counterparty + context) groups that need a draft.
The generation beat (draft_generator) consumes them. Eligibility:
  - first follow-up   → envisioned timeline overdue (now > context_required_date)
  - subsequent        → now >= nextFollowUpAt (the post-send 3/5/7 reset / cooldown clock)
AND no active draft exists for the group. Bundling = one draft per (counterparty + context).

Staleness: a dep open > STALENESS_THRESHOLD_DAYS with no thread activity, before its first
follow-up, is put into `stale_pending_validation` (the one status Spec 5 owns) and skipped.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    ContextActiveState,
    CounterpartyFollowupPreference,
    FollowupAutoDraft,
    FollowupDraft,
    FollowupDraftStatus,
    OutputClass,
    RelevanceTier,
)
from app.services.detection.inferred_dates import utc_now
from app.services.followup.thread_signals import has_thread_activity_since
from app.services.intelligence.envisioned_timeline import compute_envisioned_timeline

logger = structlog.get_logger()

_ACTIVE_DRAFT_STATUSES = [
    FollowupDraftStatus.generating.value,
    FollowupDraftStatus.ready.value,
    FollowupDraftStatus.awaiting_mark_sent.value,
]


@dataclass
class FollowupCandidate:
    context: Context
    counterparty: str
    deps: List[Commitment]        # eligible+open deps, priority-ordered (highest first)
    tone_level: int               # max priorFollowUpCount across the group
    thread_id: Optional[str]
    any_low_confidence: bool
    surface_only: bool            # pref == surface_only → generate but flag "follow-up needed"


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# Sentinel counterparty key for the user-level global default preference (Settings).
GLOBAL_DEFAULT_KEY = "__default__"


def _pref_value(row) -> Optional[FollowupAutoDraft]:
    if not row:
        return None
    try:
        return FollowupAutoDraft(row.autoDraft)
    except ValueError:
        return None


def get_auto_draft_preference(db: Session, *, user_id: UUID, counterparty: Optional[str]) -> FollowupAutoDraft:
    """Resolve the effective auto-draft preference: per-counterparty row → user global
    default (`__default__`) → `yes`."""
    if counterparty and counterparty != GLOBAL_DEFAULT_KEY:
        specific = _pref_value(db.query(CounterpartyFollowupPreference).filter(
            CounterpartyFollowupPreference.userId == user_id,
            CounterpartyFollowupPreference.counterpartyEmailOrDomain == counterparty,
        ).first())
        if specific is not None:
            return specific
    default = _pref_value(db.query(CounterpartyFollowupPreference).filter(
        CounterpartyFollowupPreference.userId == user_id,
        CounterpartyFollowupPreference.counterpartyEmailOrDomain == GLOBAL_DEFAULT_KEY,
    ).first())
    return default if default is not None else FollowupAutoDraft.yes


def has_active_draft(db: Session, *, user_id: UUID, context_id, counterparty: Optional[str]) -> bool:
    return db.query(FollowupDraft.id).filter(
        FollowupDraft.userId == user_id,
        FollowupDraft.contextId == context_id,
        FollowupDraft.counterpartyEmailOrDomain == counterparty,
        FollowupDraft.status.in_(_ACTIVE_DRAFT_STATUSES),
    ).first() is not None


def _is_low_confidence(dep: Commitment) -> bool:
    conf = dep.confidence or {}
    return str(conf.get("composite") or "").lower() == "low"


def dep_eligible(db: Session, *, dep: Commitment, context: Context, now: datetime) -> bool:
    """Overdue (first follow-up) or cooldown elapsed (subsequent)."""
    nfa = _aware(dep.nextFollowUpAt)
    if (dep.priorFollowUpCount or 0) > 0:
        # Subsequent follow-ups are gated purely on the reset clock.
        return nfa is not None and now >= nfa
    # First follow-up: respect any pre-send cooldown (snooze/reject), then envisioned overdue.
    if nfa is not None and now < nfa:
        return False
    timeline = compute_envisioned_timeline(db, dep, context)
    return bool(timeline.business_days_overdue and timeline.business_days_overdue > 0)


def apply_staleness(db: Session, *, dep: Commitment, now: datetime) -> bool:
    """One-time staleness gate before the FIRST auto-draft. Returns True if the dep was
    moved to `stale_pending_validation` (and should be skipped this sweep)."""
    if (dep.priorFollowUpCount or 0) > 0:
        return False
    created = _aware(dep.createdAt)
    if created is None:
        return False
    open_days = (now - created).days
    if open_days < settings.STALENESS_THRESHOLD_DAYS:
        return False
    since = now - timedelta(days=settings.STALENESS_THRESHOLD_DAYS)
    if has_thread_activity_since(db, user_id=dep.userId, thread_id=dep.sourceThreadId, since=since):
        return False  # recent activity → not stale
    dep.status = CommitmentStatus.stale_pending_validation
    db.add(CommitmentEventLog(
        commitmentId=dep.id,
        contextId=dep.primaryContextId,
        userId=dep.userId,
        eventType=CommitmentEventType.follow_up_staleness_prompted,
        actor="system",
        payload={"open_days": open_days, "threshold_days": settings.STALENESS_THRESHOLD_DAYS},
    ))
    return True


def find_followup_candidates(db: Session, *, user_id: UUID, now: Optional[datetime] = None) -> List[FollowupCandidate]:
    """Identify (counterparty + context) groups needing a follow-up draft. Mutates deps
    that cross the staleness gate (caller commits)."""
    now = now or utc_now()

    deps = db.query(Commitment).filter(
        Commitment.userId == user_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),  # is_current
        Commitment.relevanceTier.in_([RelevanceTier.high.value, RelevanceTier.medium_active.value]),
        Commitment.primaryContextId.isnot(None),
    ).all()

    ctx_ids = {d.primaryContextId for d in deps}
    contexts: Dict = {
        c.id: c for c in db.query(Context).filter(
            Context.id.in_(ctx_ids), Context.userId == user_id,
        ).all()
    } if ctx_ids else {}

    groups: Dict[Tuple, List[Commitment]] = {}
    surface_flags: Dict[Tuple, bool] = {}
    for dep in deps:
        ctx = contexts.get(dep.primaryContextId)
        if ctx is None or ctx.activeState not in (
            ContextActiveState.active.value, ContextActiveState.dormant.value,
        ):
            continue
        cp = dep.counterpartyEmailOrDomain
        pref = get_auto_draft_preference(db, user_id=user_id, counterparty=cp)
        if pref == FollowupAutoDraft.no:
            continue
        if apply_staleness(db, dep=dep, now=now):
            continue
        if not dep_eligible(db, dep=dep, context=ctx, now=now):
            continue
        key = (dep.primaryContextId, cp)
        groups.setdefault(key, []).append(dep)
        surface_flags[key] = (pref == FollowupAutoDraft.surface_only)

    candidates: List[FollowupCandidate] = []
    for (ctx_id, cp), grp in groups.items():
        if has_active_draft(db, user_id=user_id, context_id=ctx_id, counterparty=cp):
            continue
        grp_sorted = list(grp)
        candidates.append(FollowupCandidate(
            context=contexts[ctx_id],
            counterparty=cp,
            deps=grp_sorted,
            tone_level=max((d.priorFollowUpCount or 0) for d in grp_sorted),
            thread_id=grp_sorted[0].sourceThreadId,
            any_low_confidence=any(_is_low_confidence(d) for d in grp_sorted),
            surface_only=surface_flags[(ctx_id, cp)],
        ))
    return candidates
