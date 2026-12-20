"""Context Active Determination state machine (Spec A).

Maintains the `activeState` field on Context rows: active | dormant | closed | soft_linked.

Transitions (per spec):

  active   → dormant   : 14 calendar days no triggering message and no engagement,
                         OR all high-tier records on the context are closed.
  dormant  → closed    : dormancy + at least one corroborating signal (CRM stage
                         closure, prior counterparty dismissal, explicit user inaction).
                         Dormancy alone never closes a context.
  dormant  → active    : new triggering message arrives.
  closed   → active    : reactivation — closed ≤90 days ago and inbound arrives.
  closed   → (new ctx) : >90 days closed and inbound arrives → caller creates a new
                         Context with softLinkedFromId pointing here.

Terminal-closure re-evaluation:
  When a record closes terminally and no current records remain on the context,
  the caller invokes determine_active_state(); if it returns 'closed', the context
  transitions to closed. If 'active', the context flips to the No-Detection State
  (isNoDetection=true) so it appears in the Review Queue.

All transitions write a `context_state_changed` CommitmentEventLog row with the
old + new state and the triggering reason.

Module is pure where possible; the writing-side helpers take a Session and
return the updated Context.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional

import structlog
from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    ContextActiveState,
    OutputClass,
    RelevanceTier,
)

logger = structlog.get_logger()


# Number of calendar days with no triggering message AND no engagement before
# active → dormant. Spec calls out 14d explicitly.
DORMANCY_THRESHOLD_DAYS = 14
REEVAL_WEEKLY_DORMANT_DAYS = 7
REEVAL_MONTHLY_DAYS = 60


@dataclass
class ActiveStateDecision:
    """Output of determine_active_state()."""
    new_state: ContextActiveState
    confidence: float
    reasoning: str
    is_no_detection: bool = False


def _has_high_tier_open_record(db: Session, context_id) -> bool:
    return db.query(Commitment.id).filter(
        and_(
            Commitment.primaryContextId == context_id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.relevanceTier == RelevanceTier.high.value,
        )
    ).first() is not None


def _has_any_open_record(db: Session, context_id) -> bool:
    return db.query(Commitment.id).filter(
        and_(
            Commitment.primaryContextId == context_id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        )
    ).first() is not None


def _last_engagement_ts(db: Session, context_id) -> Optional[datetime]:
    """Most recent engagement timestamp across all records on the context."""
    result = db.query(Commitment.engagementResetAt).filter(
        and_(
            Commitment.primaryContextId == context_id,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.engagementResetAt.isnot(None),
        )
    ).order_by(Commitment.engagementResetAt.desc()).first()
    return result[0] if result else None


def determine_active_state(
    db: Session,
    context: Context,
    *,
    triggering_message_at: Optional[datetime] = None,
    corroborating_signals: Optional[Iterable[str]] = None,
) -> ActiveStateDecision:
    """Decide what state the context SHOULD be in given current facts.

    Does NOT write to the DB — caller decides whether to apply the transition.

    `corroborating_signals` is a list of evidence strings from the caller. Spec
    requires at least one for dormant → closed. Examples: "crm_stage_closed_won",
    "crm_stage_closed_lost", "user_inaction_explicit", "all_records_dismissed".
    """
    now = datetime.now(timezone.utc)
    corroborating = list(corroborating_signals or [])

    has_high_open = _has_high_tier_open_record(db, context.id)
    has_any_open = _has_any_open_record(db, context.id)

    # If there's an inbound triggering message right now, context is active.
    if triggering_message_at is not None and has_any_open:
        return ActiveStateDecision(
            new_state=ContextActiveState.active,
            confidence=0.95,
            reasoning="inbound triggering message with open records",
        )

    last_engagement = _last_engagement_ts(db, context.id)
    last_signal = max(
        x for x in [
            context.updatedAt,
            context.lastEvaluatedAt,
            last_engagement,
            triggering_message_at,
        ] if x is not None
    ) if any([context.updatedAt, context.lastEvaluatedAt, last_engagement, triggering_message_at]) else None
    days_since = (now - last_signal).days if last_signal is not None else 9999

    # Terminal-closure case: no current records on context.
    if not has_any_open:
        # No open records — context flips to No-Detection unless corroborating signals close it.
        if corroborating:
            return ActiveStateDecision(
                new_state=ContextActiveState.closed,
                confidence=0.85,
                reasoning="no open records + corroborating closure signal: " + ", ".join(corroborating),
            )
        return ActiveStateDecision(
            new_state=ContextActiveState.active,
            confidence=0.60,
            reasoning="no current records — flagging No-Detection State",
            is_no_detection=True,
        )

    # Has open records — dormancy check.
    if days_since >= DORMANCY_THRESHOLD_DAYS and not has_high_open:
        # All high records gone, dormancy threshold crossed.
        if corroborating:
            return ActiveStateDecision(
                new_state=ContextActiveState.closed,
                confidence=0.80,
                reasoning=f"dormant {days_since}d + corroborating: " + ", ".join(corroborating),
            )
        return ActiveStateDecision(
            new_state=ContextActiveState.dormant,
            confidence=0.75,
            reasoning=f"dormant {days_since}d, no high-tier open record, no corroborating signal",
        )

    return ActiveStateDecision(
        new_state=ContextActiveState.active,
        confidence=0.90,
        reasoning="open records present, within engagement window",
    )


def apply_active_state(
    db: Session,
    context: Context,
    decision: ActiveStateDecision,
    *,
    triggering_event_id: Optional[uuid.UUID] = None,
    actor: str = "system",
) -> bool:
    """Apply a state-machine decision to a Context. Writes a CommitmentEventLog row.

    Returns True if anything changed (state or no-detection flag), False otherwise.
    """
    changed = False
    now = datetime.now(timezone.utc)

    prev_state = context.activeState
    prev_no_detect = context.isNoDetection

    new_state_val = decision.new_state.value
    if new_state_val != prev_state:
        context.activeState = new_state_val
        context.activeStateChangedAt = now
        context.activeStateConfidence = decision.confidence
        db.add(CommitmentEventLog(
            id=uuid.uuid4(),
            commitmentId=None,
            contextId=context.id,
            userId=context.userId,
            eventType=CommitmentEventType.context_state_changed,
            actor=actor,
            payload={
                "previous_state": prev_state,
                "new_state": new_state_val,
                "confidence": decision.confidence,
                "reasoning": decision.reasoning,
                "triggering_event_id": str(triggering_event_id) if triggering_event_id else None,
            },
        ))
        changed = True

    if decision.is_no_detection != prev_no_detect:
        context.isNoDetection = decision.is_no_detection
        evt_type = (
            CommitmentEventType.context_no_detection_flagged
            if decision.is_no_detection
            else CommitmentEventType.context_no_detection_cleared
        )
        db.add(CommitmentEventLog(
            id=uuid.uuid4(),
            commitmentId=None,
            contextId=context.id,
            userId=context.userId,
            eventType=evt_type,
            actor=actor,
            payload={
                "reasoning": decision.reasoning,
                "triggering_event_id": str(triggering_event_id) if triggering_event_id else None,
            },
        ))
        changed = True

    context.lastEvaluatedAt = now
    return changed


def find_or_create_for_inbound(
    db: Session,
    user_id,
    context: Optional[Context],
    *,
    inbound_at: Optional[datetime] = None,
) -> Optional[Context]:
    """Reactivation routing for inbound messages on previously-closed contexts.

    - If context is None → no routing decision; caller proceeds.
    - If context is active/dormant → reactivate to active (no new context).
    - If context closed within CONTEXT_REACTIVATION_DAYS → flip back to active.
    - If context closed beyond window → create new Context softLinkedFromId=prior.
      The new context inherits user, type, name, account references. Records do NOT
      carry over.

    Returns the context the caller should attach the new commitment to.
    """
    if context is None:
        return None

    now = inbound_at or datetime.now(timezone.utc)
    state = context.activeState

    if state in (ContextActiveState.active.value, ContextActiveState.dormant.value):
        if state == ContextActiveState.dormant.value:
            context.activeState = ContextActiveState.active.value
            context.activeStateChangedAt = now
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=None,
                contextId=context.id,
                userId=user_id,
                eventType=CommitmentEventType.context_state_changed,
                actor="system",
                payload={
                    "previous_state": "dormant",
                    "new_state": "active",
                    "reason": "inbound_on_dormant",
                },
            ))
        return context

    if state == ContextActiveState.closed.value:
        closed_at = context.activeStateChangedAt or context.updatedAt or context.createdAt
        days_since_close = (now - closed_at).days if closed_at else 9999
        if days_since_close <= settings.CONTEXT_REACTIVATION_DAYS:
            context.activeState = ContextActiveState.active.value
            context.activeStateChangedAt = now
            db.add(CommitmentEventLog(
                id=uuid.uuid4(),
                commitmentId=None,
                contextId=context.id,
                userId=user_id,
                eventType=CommitmentEventType.context_state_changed,
                actor="system",
                payload={
                    "previous_state": "closed",
                    "new_state": "active",
                    "reason": "inbound_within_reactivation_window",
                    "days_since_close": days_since_close,
                },
            ))
            return context

        # Beyond reactivation window → spawn soft-linked successor context.
        new_ctx = Context(
            id=uuid.uuid4(),
            userId=user_id,
            type=context.type,
            name=context.name,
            accountId=context.accountId,
            accountIds=context.accountIds,
            parentContextId=context.parentContextId,
            stage=context.stage,
            softLinkedFromId=context.id,
            activeState=ContextActiveState.active.value,
            activeStateChangedAt=now,
        )
        db.add(new_ctx)
        db.flush()
        db.add(CommitmentEventLog(
            id=uuid.uuid4(),
            commitmentId=None,
            contextId=new_ctx.id,
            userId=user_id,
            eventType=CommitmentEventType.context_soft_linked,
            actor="system",
            payload={
                "predecessor_context_id": str(context.id),
                "days_since_close": days_since_close,
                "predecessor_closed_at": closed_at.isoformat() if closed_at else None,
            },
        ))
        return new_ctx

    # soft_linked or unknown — treat as active.
    return context
