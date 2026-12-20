"""Counterparty Commitment Prioritization dashboard (Prioritization v8).

GET /api/counterparty-dashboard
  Returns a scored list of every active context the user is waiting on someone else for,
  organized into three sections by the composite score:
    - main:                   score >= PRIORITIZATION_LOW_URGENCY_THRESHOLD
    - low_urgency_cards:      score <  PRIORITIZATION_LOW_URGENCY_THRESHOLD ("Tracked but not urgent")
    - needs_clarification:    low date-confidence items (T2_system_default / T3_prompt)

  Cards group by primaryContextId. Highest-scoring open dep drives title/subtitle/score.
  Other open deps go in `other_records` (compact list).

  Lazy-refresh-on-open was REMOVED in Prioritization v9 (Out of Scope). Re-scoring now
  happens on triggers + the periodic rescore-stale beat, never on dashboard open.
  `stale_rescored_count` is retained in the response (always 0) for client compat.

  Deterministic trajectory drift (v9 §4) is applied to the displayed score at render
  time without re-scoring. Session-stable sort is enforced by the client.

GET /api/counterparty-dashboard/review-queue?segment=...&page=...&page_size=...
  Two segments — medium-confidence records, no-detection contexts. Spec A §Review Queue.

POST /api/counterparty-dashboard/review-queue/{record_id}/confirm | edit | dismiss
POST /api/counterparty-dashboard/review-queue/{context_id}/add-waiting-on
POST /api/counterparty-dashboard/review-queue/{context_id}/dismiss-context

Auth: all endpoints require Depends(get_current_user).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.feedback_helpers import derive_failure_stage, snapshot_commitment
from app.models import (
    Account,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    ContextActiveState,
    FeedbackType,
    OutputClass,
    RelevanceTier,
    SuggestionFeedback,
    User,
)
from app.services.intelligence.counterparty_decay import drift_composite
from app.services.intelligence.envisioned_timeline import compute_envisioned_timeline

logger = structlog.get_logger()
router = APIRouter()


def _date_confidence_for(commitment: Commitment, timeline_confidence: str) -> str:
    """Three-tier confidence for ConfidenceDateBadge styling (v8 §1)."""
    if commitment.dateSource == "explicit":
        return "high"
    if timeline_confidence in ("high", "medium", "low"):
        return timeline_confidence
    return "low"


def _serialize_record(c: Commitment, *, drift_now: Optional[datetime] = None) -> Dict[str, Any]:
    """Serialize a Commitment row to a CounterpartyRecord-shaped dict.

    Applies deterministic trajectory drift for display purposes without mutating
    the persisted subscores (session-stable sort — drift updates the displayed
    score visually but the snapshot taken at mount drives ordering on the client).
    """
    # LLM scoring removed — drift starts from the constant baseline (penalty 5,
    # trajectory 5) and varies only by failed-nudge count, exactly as it already
    # did when the persisted subscores were NULL.
    composite, drift = drift_composite(
        cached_penalty=None,
        cached_trajectory=None,
        last_scored_at=None,
        failed_nudge_count=c.failedNudgeCount or 0,
        now=drift_now,
    )
    return {
        "id": str(c.id),
        "title": c.title or (c.description[:80] if c.description else ""),
        "description": c.description,
        "actor_name": c.counterpartyName,
        "actor_email_or_domain": c.counterpartyEmailOrDomain,
        "actor_kind": c.counterpartyKind.value if c.counterpartyKind else None,
        "due_date": (c.deadlines or {}).get("explicit_deadline"),
        "date_source": c.dateSource,
        "status": c.status.value,
        "relevance_tier": c.relevanceTier,
        "source_thread_id": c.sourceThreadId,
        "detection_reasoning": c.detectionReasoning,
        "source_text": c.sourceText,
        "context_id": str(c.primaryContextId) if c.primaryContextId else None,
        "penalty_score": None,
        "trajectory_score": None,
        "drifted_trajectory": drift.drifted_trajectory,
        "drifted_composite": composite,
        "drift_bd_bump": drift.business_day_bump,
        "drift_nudge_bump": drift.nudge_bump,
        "final_score": None,
        "priority_justification": None,
        "lineage_chain_id": str(c.lineageChainId) if c.lineageChainId else None,
        "lineage_generation": c.lineageGeneration,
        "created_at": c.createdAt.isoformat() if c.createdAt else None,
        "score_staleness": None,
        # Follow-up Execution (Spec 5) cadence clock.
        "next_follow_up_at": c.nextFollowUpAt.isoformat() if c.nextFollowUpAt else None,
        "prior_follow_up_count": c.priorFollowUpCount,
    }


class _DashboardPrefetch:
    """Per-request lookups for the dashboard, loaded in 3 queries instead of 3 per card.

    Rollout 04 phase 1: the dashboard did `1 + 3·C` queries (Account, active
    FollowupDraft, auto-draft preference — one each per card). Now: one Account
    `IN`, one FollowupDraft `IN` over the visible contexts, one preference scan.
    Semantics match `get_auto_draft_preference` (specific → `__default__` → yes)
    and the per-card "latest active draft" query.
    """

    def __init__(self, db: Session, *, user_id: UUID, contexts: List[Context]):
        from app.models import CounterpartyFollowupPreference, FollowupDraft
        from app.services.followup.trigger import GLOBAL_DEFAULT_KEY, _pref_value

        account_ids = {c.accountId for c in contexts if c.accountId}
        self.accounts_by_id: Dict[UUID, Account] = {
            a.id: a for a in (
                db.query(Account).filter(Account.id.in_(account_ids), Account.userId == user_id).all() if account_ids else []
            )
        }

        context_ids = [c.id for c in contexts]
        self.latest_draft: Dict[tuple, Any] = {}
        if context_ids:
            from app.services.followup.followup_service import active_drafts_query
            drafts = (
                active_drafts_query(db, user_id)
                .filter(FollowupDraft.contextId.in_(context_ids))
                .order_by(desc(FollowupDraft.generatedAt))
                .all()
            )
            for d in drafts:  # ordered newest first → first seen wins
                self.latest_draft.setdefault((d.contextId, d.counterpartyEmailOrDomain), d)

        self._global_default_key = GLOBAL_DEFAULT_KEY
        self._pref_value = _pref_value
        self.prefs: Dict[str, Any] = {}
        for row in db.query(CounterpartyFollowupPreference).filter(
            CounterpartyFollowupPreference.userId == user_id,
        ).all():
            value = _pref_value(row)
            if value is not None:
                self.prefs[row.counterpartyEmailOrDomain] = value

    def account_name(self, context: Context) -> Optional[str]:
        acc = self.accounts_by_id.get(context.accountId) if context.accountId else None
        return acc.name if acc else None

    def active_draft(self, context: Context, counterparty: Optional[str]):
        return self.latest_draft.get((context.id, counterparty))

    def auto_draft_preference(self, counterparty: Optional[str]):
        from app.models import FollowupAutoDraft

        if counterparty and counterparty != self._global_default_key:
            specific = self.prefs.get(counterparty)
            if specific is not None:
                return specific
        default = self.prefs.get(self._global_default_key)
        return default if default is not None else FollowupAutoDraft.yes


def _followup_card_state(
    db: Session,
    context: Context,
    lead: Commitment,
    prefetch: Optional[_DashboardPrefetch] = None,
) -> Dict[str, Any]:
    """Spec 5 §9 action-coordination state for a card: any active draft + the lead dep's
    next-nudge time + the per-counterparty auto-draft preference."""
    if prefetch is not None:
        draft = prefetch.active_draft(context, lead.counterpartyEmailOrDomain)
        auto = prefetch.auto_draft_preference(lead.counterpartyEmailOrDomain)
    else:
        from app.models import FollowupDraft
        from app.services.followup.followup_service import active_drafts_query
        from app.services.followup.trigger import get_auto_draft_preference
        draft = active_drafts_query(db, context.userId).filter(
            FollowupDraft.contextId == context.id,
            FollowupDraft.counterpartyEmailOrDomain == lead.counterpartyEmailOrDomain,
        ).order_by(desc(FollowupDraft.generatedAt)).first()
        auto = get_auto_draft_preference(db, user_id=context.userId, counterparty=lead.counterpartyEmailOrDomain)
    return {
        "has_draft": draft is not None,
        "draft_id": str(draft.id) if draft else None,
        "draft_status": draft.status.value if draft else None,
        "next_follow_up_at": lead.nextFollowUpAt.isoformat() if lead.nextFollowUpAt else None,
        "auto_draft": auto.value,
    }


def _build_card(
    db: Session,
    *,
    context: Context,
    records: List[Commitment],
    drift_now: Optional[datetime] = None,
    prefetch: Optional[_DashboardPrefetch] = None,
) -> Dict[str, Any]:
    """Build a single BlockerCard payload from a context + its open records.

    Highest-scoring open dep drives title/subtitle. Others go in other_records.
    """
    if not records:
        return {}
    # Sort by drifted composite desc.
    serialized = [_serialize_record(r, drift_now=drift_now) for r in records]
    serialized.sort(key=lambda x: x.get("drifted_composite") or 0, reverse=True)
    lead = serialized[0]
    others = serialized[1:]

    account_name = None
    if prefetch is not None:
        account_name = prefetch.account_name(context)
    elif context.accountId:
        acc = db.query(Account).filter(Account.id == context.accountId, Account.userId == context.userId).first()
        if acc:
            account_name = acc.name

    # Timeline & date confidence for the lead record.
    lead_record_row = next((r for r in records if str(r.id) == lead["id"]), records[0])
    timeline = compute_envisioned_timeline(db, lead_record_row, context)
    date_conf = _date_confidence_for(lead_record_row, timeline.confidence)

    # Subtitle: Who — What — By when
    actor_label = lead["actor_name"] or lead["actor_email_or_domain"] or "(unknown)"
    by_when = "—"
    if timeline.target_date:
        by_when = timeline.target_date.isoformat()
    elif lead["due_date"]:
        by_when = str(lead["due_date"])

    return {
        "context_id": str(context.id),
        "context_name": context.name,
        "context_type": context.type.value if context.type else None,
        "context_stage": context.stage,
        "account_name": account_name,
        "title": (
            f"{account_name or ''} — {context.name}".strip(" —")
            if account_name else context.name
        ),
        "subtitle": f"{actor_label} — {lead['description'][:80] if lead['description'] else lead['title']} — {by_when}",
        "lead_record": lead,
        "other_records": others,
        "composite_score": lead["drifted_composite"],
        "trajectory_reasoning": (lead.get("priority_justification") or {}).get("trajectory_justification"),
        "date_confidence": date_conf,
        "envisioned_timeline_source": timeline.source,
        "envisioned_target_date": timeline.target_date.isoformat() if timeline.target_date else None,
        "business_days_remaining": timeline.business_days_remaining,
        "business_days_overdue": timeline.business_days_overdue,
        "soft_linked_from_id": str(context.softLinkedFromId) if context.softLinkedFromId else None,
        "is_no_detection": context.isNoDetection,
        "followup": _followup_card_state(db, context, lead_record_row, prefetch=prefetch),
    }


@router.get("")
async def get_dashboard(
    include_low_urgency: bool = Query(True, description="Include items below threshold in low_urgency_cards"),
    context_id: Optional[UUID] = Query(None, description="Filter to a single context"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Counterparty Commitment Prioritization dashboard payload."""
    # Lazy-refresh-on-open removed (Prioritization v9). Re-scoring happens on triggers
    # and the periodic rescore-stale beat — never on dashboard open. Retained as 0 for
    # client compatibility.
    stale_rescored_count = 0

    # Load all open counterparty records, grouped by primary context.
    q = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.relevanceTier.in_([
            RelevanceTier.high.value,
            RelevanceTier.medium_active.value,
        ]),
        Commitment.primaryContextId.isnot(None),
    )
    if context_id is not None:
        q = q.filter(Commitment.primaryContextId == context_id)
    rows = q.order_by(desc(Commitment.createdAt)).all()

    by_context: Dict[UUID, List[Commitment]] = {}
    for r in rows:
        by_context.setdefault(r.primaryContextId, []).append(r)

    # Build cards.
    threshold = settings.PRIORITIZATION_LOW_URGENCY_THRESHOLD
    drift_now = datetime.now(timezone.utc)
    cards: List[Dict[str, Any]] = []
    low_urgency: List[Dict[str, Any]] = []
    needs_clarification: List[Dict[str, Any]] = []

    context_ids = list(by_context.keys())
    contexts = (
        db.query(Context)
        .filter(Context.id.in_(context_ids), Context.userId == current_user.id)
        .all()
        if context_ids else []
    )
    contexts_by_id = {c.id: c for c in contexts}
    prefetch = _DashboardPrefetch(db, user_id=current_user.id, contexts=contexts)

    for ctx_id, records in by_context.items():
        ctx = contexts_by_id.get(ctx_id)
        if ctx is None or ctx.activeState == ContextActiveState.closed.value:
            continue
        card = _build_card(db, context=ctx, records=records, drift_now=drift_now, prefetch=prefetch)
        if not card:
            continue
        score = card["composite_score"] or 0
        date_conf = card["date_confidence"]

        if score < threshold:
            if include_low_urgency:
                low_urgency.append(card)
        else:
            cards.append(card)

        if date_conf == "low":
            needs_clarification.append(card)

    cards.sort(key=lambda c: c.get("composite_score") or 0, reverse=True)
    low_urgency.sort(key=lambda c: c.get("composite_score") or 0, reverse=True)

    # Badge counts for the review queue.
    badge_counts = _compute_review_queue_badge_counts(db, current_user.id)

    return {
        "cards": cards,
        "low_urgency_cards": low_urgency,
        "needs_clarification": needs_clarification,
        "stale_rescored_count": stale_rescored_count,
        "badge_counts": badge_counts,
        "thresholds": {
            "low_urgency": threshold,
        },
        "generated_at": drift_now.isoformat(),
    }


def _compute_review_queue_badge_counts(db: Session, user_id: UUID) -> Dict[str, int]:
    """Counts for the Review Queue (Spec A §Review Queue)."""
    medium_count = db.query(func.count(Commitment.id)).filter(
        Commitment.userId == user_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.relevanceTier == RelevanceTier.medium_active.value,
    ).scalar() or 0
    no_det_count = db.query(func.count(Context.id)).filter(
        Context.userId == user_id,
        Context.isNoDetection.is_(True),
        Context.activeState != ContextActiveState.closed.value,
    ).scalar() or 0
    return {
        "review_queue_medium_confidence": int(medium_count),
        "review_queue_no_detection": int(no_det_count),
    }


@router.get("/review-queue")
async def get_review_queue(
    segment: str = Query("medium_confidence", regex="^(medium_confidence|no_detection)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Two-segment Review Queue: medium-confidence records OR no-detection contexts."""
    offset = (page - 1) * page_size

    if segment == "medium_confidence":
        q = db.query(Commitment).filter(
            Commitment.userId == current_user.id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.relevanceTier == RelevanceTier.medium_active.value,
        ).order_by(desc(Commitment.createdAt))
        total = q.count()
        rows = q.offset(offset).limit(page_size).all()
        items = [_serialize_record(r) for r in rows]
    else:  # no_detection
        q = db.query(Context).filter(
            Context.userId == current_user.id,
            Context.isNoDetection.is_(True),
            Context.activeState != ContextActiveState.closed.value,
        ).order_by(desc(Context.updatedAt))
        total = q.count()
        rows = q.offset(offset).limit(page_size).all()
        items = [
            {
                "context_id": str(c.id),
                "context_name": c.name,
                "context_type": c.type.value if c.type else None,
                "stage": c.stage,
                "active_state": c.activeState,
                "last_evaluated_at": c.lastEvaluatedAt.isoformat() if c.lastEvaluatedAt else None,
                "updated_at": c.updatedAt.isoformat() if c.updatedAt else None,
            }
            for c in rows
        ]

    return {
        "segment": segment,
        "page": page,
        "page_size": page_size,
        "total": total,
        "items": items,
    }


@router.post("/review-queue/{record_id}/confirm")
async def confirm_record(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Promote a medium-confidence record to high. Resets the decay counter."""
    record = db.query(Commitment).filter(
        Commitment.id == record_id, Commitment.userId == current_user.id,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    record.relevanceTier = RelevanceTier.high.value
    record.engagementResetAt = datetime.now(timezone.utc)
    record.decayDayCount = 0
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=current_user.id,
        eventType=CommitmentEventType.counterparty_record_evaluated,
        actor=current_user.email,
        payload={"action": "confirm", "prior_tier": "medium_active"},
    ))
    # Feedback Signal Standards — capture the correction for calibration/training.
    db.add(SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.confirm,
        commitmentId=record.id,
        pipeline="counterparty_v1",
        originalSuggestion=snapshot_commitment(record),
        commitmentType=record.type,
        flags=record.flags,
    ))
    db.commit()
    return {"id": str(record.id), "relevance_tier": record.relevanceTier}


@router.post("/review-queue/{record_id}/dismiss")
async def dismiss_record(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Permanently dismiss a record. Removes from all surfaces; excluded from future secondary input."""
    record = db.query(Commitment).filter(
        Commitment.id == record_id, Commitment.userId == current_user.id,
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Record not found")
    record.status = CommitmentStatus.dismissed
    record.dismissedAt = datetime.now(timezone.utc)
    record.engagementResetAt = datetime.now(timezone.utc)
    from app.services.detection.completion_service import close_linked_task
    close_linked_task(db, record)
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=current_user.id,
        eventType=CommitmentEventType.counterparty_record_dismissed,
        actor=current_user.email,
        payload={"source": "review_queue"},
    ))
    # Feedback Signal Standards — capture the dismissal for calibration/training.
    db.add(SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.dismiss,
        commitmentId=record.id,
        pipeline="counterparty_v1",
        reasonCategory="review_queue_dismiss",
        originalSuggestion=snapshot_commitment(record),
        commitmentType=record.type,
        flags=record.flags,
        failureStage=derive_failure_stage("review_queue_dismiss"),
    ))
    db.commit()
    return {"id": str(record.id), "status": record.status.value}


@router.post("/review-queue/{context_id}/dismiss-context")
async def dismiss_context(
    context_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Mark a No-Detection-State context closed."""
    ctx = db.query(Context).filter(
        Context.id == context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")
    ctx.activeState = ContextActiveState.closed.value
    ctx.activeStateChangedAt = datetime.now(timezone.utc)
    ctx.isNoDetection = False
    db.add(CommitmentEventLog(
        commitmentId=None,
        contextId=ctx.id,
        userId=current_user.id,
        eventType=CommitmentEventType.context_state_changed,
        actor=current_user.email,
        payload={
            "previous_state": "active",
            "new_state": "closed",
            "reason": "user_dismiss_no_detection",
        },
    ))
    db.commit()
    return {"id": str(ctx.id), "active_state": ctx.activeState}


# ---------------------------------------------------------------------------
# WOO Responsibility Gate — suppressed-WOO review + restore
# ---------------------------------------------------------------------------

@router.get("/suppressed")
async def get_suppressed(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Everything the WOO Responsibility Gate hid — so over-suppression is visible, not silent.

    - records: individual "waiting on others" cards hidden by Gate B (dependency test).
    - contexts: whole contexts where Gate A judged someone else responsible (no WOO
      creation runs there until the user restores).
    """
    rows = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.suppressedByGate.isnot(None),
    ).order_by(desc(Commitment.createdAt)).all()
    records = []
    for r in rows:
        item = _serialize_record(r)
        item["suppressed_by_gate"] = r.suppressedByGate
        records.append(item)

    # Gate A — contexts flagged "someone else is responsible" above the suppress threshold
    # and not yet overridden by the user.
    threshold = settings.WOO_RESPONSIBILITY_SUPPRESS_THRESHOLD
    ctx_rows = db.query(Context).filter(
        Context.userId == current_user.id,
        Context.responsibilityAssessment.isnot(None),
        Context.responsibilityAssessment["decision"].astext == "other",
        Context.activeState != ContextActiveState.closed.value,
    ).all()
    contexts = []
    for c in ctx_rows:
        ra = c.responsibilityAssessment or {}
        if ra.get("override"):
            continue
        try:
            conf = float(ra.get("confidence") or 0.0)
        except (TypeError, ValueError):
            conf = 0.0
        if conf < threshold:
            continue
        contexts.append({
            "context_id": str(c.id),
            "context_name": c.name,
            "context_type": c.type.value if c.type else None,
            "confidence": conf,
            "reasoning": ra.get("reasoning"),
            "evaluated_at": ra.get("evaluatedAt"),
        })

    return {"records": records, "contexts": contexts}


@router.post("/suppressed/{record_id}/restore")
async def restore_suppressed_record(
    record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Un-hide a Gate-B-suppressed WOO: promote to high + clear the marker. Logs a
    false_negative so the gate learns it over-suppressed."""
    record = db.query(Commitment).filter(
        Commitment.id == record_id,
        Commitment.userId == current_user.id,
        Commitment.suppressedByGate.isnot(None),
    ).first()
    if not record:
        raise HTTPException(status_code=404, detail="Suppressed record not found")
    prior_gate = record.suppressedByGate
    record.suppressedByGate = None
    record.relevanceTier = RelevanceTier.high.value
    record.engagementResetAt = datetime.now(timezone.utc)
    record.decayDayCount = 0
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=current_user.id,
        eventType=CommitmentEventType.counterparty_record_evaluated,
        actor=current_user.email,
        payload={"action": "restore_suppressed", "prior_gate": prior_gate},
    ))
    db.add(SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.false_negative,
        commitmentId=record.id,
        pipeline="counterparty_v1",
        reasonCategory=f"woo_gate_over_suppressed_{prior_gate}",
        originalSuggestion=snapshot_commitment(record),
        commitmentType=record.type,
        flags=record.flags,
        failureStage=derive_failure_stage("woo_gate_over_suppressed"),
    ))
    db.commit()
    return {"id": str(record.id), "relevance_tier": record.relevanceTier}


@router.post("/suppressed/context/{context_id}/restore")
async def restore_suppressed_context(
    context_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Un-suppress a Gate-A context: set a sticky override so WOO detection runs there again
    (and won't be re-suppressed by a later automatic re-evaluation)."""
    ctx = db.query(Context).filter(
        Context.id == context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")
    ra = dict(ctx.responsibilityAssessment or {})
    ra["override"] = "user"
    ctx.responsibilityAssessment = ra
    db.add(CommitmentEventLog(
        commitmentId=None,
        contextId=ctx.id,
        userId=current_user.id,
        eventType=CommitmentEventType.context_state_changed,
        actor=current_user.email,
        payload={"action": "restore_woo_responsibility", "prior": ra.get("decision")},
    ))
    db.commit()
    return {"id": str(ctx.id), "override": "user"}
