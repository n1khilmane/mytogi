"""Counterparty Commitment Completion Detection — closure service (Spec 4).

Closes a counterparty *dependency* (outputClass=counterparty_commitment) because it
was FULFILLED. This is the fulfillment side of the Fulfillment-vs-Reshape boundary:
reshape/cancellation stays in the Counterparty Commitment Detection pipeline
(close_with_successor / close_moot); fulfillment is owned here.

Channel 2 (inbound signal match) is driven by the per-record evaluator's
`close_fulfilled` decision (single batched LLM call per inbound — see
counterparty_evaluator). `route_fulfillment_decision()` is the entry point the
evaluator calls. Confidence routing (closure_confidence, binary high/low):

    high + cited evidence   -> auto-close (status=completed), Undo Window applies
    low  (or caveated)      -> status=closure_pending_review ("Possible closure detected")
    no cited evidence       -> invalid -> no close (treated as still_open / no_change)

prior_undo_count forcing: after an undo, the next closure on the dependency is forced
to low confidence (→ closure_pending_review) regardless of model confidence; the
forcing resets once a confirmed closure sticks one Undo Window without an undo
(handled by the seal sweep in jobs).

Writes dependency status transitions through the Counterparty Commitment Detection
spec's status contract (the implementation write path is direct, per Spec 4 §Status
Field Ownership). All helpers are sync + flush-only; the caller owns the transaction
and realtime emission. Status schema predicates live in
services/intelligence/dependency_status.py.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    ClosureChannel,
    ClosureEngagementState,
    ClosureReason,
    Commitment,
    CommitmentDirection,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    Context,
    ContextActiveState,
    OutputClass,
)
from app.services.detection.completion_service import (
    close_linked_task,
    reopen_linked_task,
    undo_counterparty_cascade,
    undo_until,
)

logger = structlog.get_logger()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_forced_low(record: Commitment) -> bool:
    """prior_undo_count forcing — the next closure after an undo is forced low."""
    return (record.priorUndoCount or 0) > 0


def _seed_closure_feedback(db: Session, record: Commitment, *, kind: str, reason_category: str) -> None:
    """Seed a closure-lifecycle SuggestionFeedback row (pipeline='closure_v1') for SYSTEM /
    cascade closures (auto-close, context-complete/undo) so a later user reopen/dismiss forms
    a legible correction pair in the Feedback dashboard. Guarded to counterparty rows; never
    raises (a feedback failure must not block a closure). Inline imports dodge import cycles."""
    try:
        from app.feedback_helpers import snapshot_commitment
        from app.models import FeedbackType, OutputClass, SuggestionFeedback
        if record.outputClass != OutputClass.counterparty_commitment:
            return
        db.add(SuggestionFeedback(
            userId=record.userId,
            feedbackType=(FeedbackType.confirm if kind == "confirm" else FeedbackType.reopen),
            commitmentId=record.id,
            pipeline="closure_v1",
            reasonCategory=reason_category,
            originalSuggestion=snapshot_commitment(record),
            commitmentType=record.type,
            flags=record.flags,
        ))
    except Exception as e:  # noqa: BLE001 — feedback is best-effort
        logger.warning("closure_feedback_seed_failed", error=str(e), reason=reason_category)


def route_fulfillment_decision(
    db: Session,
    *,
    record: Commitment,
    confidence: float,
    fulfilling_evidence: Optional[str],
    reasoning: str,
    artifact_id: Optional[str],
    triggering_event_id: UUID,
    high_threshold: float,
    actor: str = "system",
) -> str:
    """Channel-2 routing for a per-record `close_fulfilled` decision.

    Returns one of: "auto_closed" | "closure_pending_review" | "no_change_no_evidence".
    """
    evidence = (fulfilling_evidence or "").strip()
    if not evidence:
        # Evidence-grounding: a fulfillment without cited evidence is invalid.
        logger.info("counterparty_fulfillment_no_evidence", commitment_id=str(record.id))
        return "no_change_no_evidence"

    if confidence >= high_threshold and not _is_forced_low(record):
        apply_counterparty_fulfillment_close(
            db,
            record=record,
            actor=actor,
            confidence=confidence,
            fulfilling_evidence=evidence,
            artifact_id=artifact_id,
            reasoning=reasoning,
            triggering_event_id=triggering_event_id,
        )
        return "auto_closed"

    suggest_counterparty_closure(
        db,
        record=record,
        confidence=confidence,
        fulfilling_evidence=evidence,
        artifact_id=artifact_id,
        reasoning=reasoning,
        triggering_event_id=triggering_event_id,
    )
    return "closure_pending_review"


def apply_counterparty_fulfillment_close(
    db: Session,
    *,
    record: Commitment,
    actor: str,
    confidence: Optional[float],
    fulfilling_evidence: Optional[str],
    artifact_id: Optional[str],
    reasoning: str,
    triggering_event_id: Optional[UUID],
) -> Tuple[CommitmentStatus, datetime]:
    """High-confidence auto-close (Channel 2) or confirmed low-confidence close.

    Sets the closure fields + engagement state and writes a `dependency_closed` event.
    Returns (status, undoUntil). Idempotent on an already-completed record.
    Caller commits.
    """
    now = _now()
    if record.status == CommitmentStatus.completed and record.completedAt is not None:
        return record.status, undo_until(record.completedAt)

    record.status = CommitmentStatus.completed
    record.completedAt = now
    record.closureChannel = ClosureChannel.inbound_signal_match.value
    record.closureReason = ClosureReason.inbound_signal_match.value
    record.closureConfidence = confidence
    record.closureArtifactId = artifact_id
    record.closureDetectionAt = now
    # verificationAt sealed when the Undo Window closes (seal sweep) or on explicit confirm.
    record.closureVerificationAt = None
    record.closureEngagementState = ClosureEngagementState.pending.value
    if triggering_event_id is not None:
        record.triggeringEventId = triggering_event_id
    close_linked_task(db, record, now=now)

    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.dependency_closed,
        actor=actor,
        payload={
            "closure_channel": ClosureChannel.inbound_signal_match.value,
            "closure_reason": ClosureReason.inbound_signal_match.value,
            "confidence": confidence,
            "fulfilling_evidence": (fulfilling_evidence or "")[:2000] or None,
            "inbound_message_ref": artifact_id,
            "reasoning": (reasoning or "")[:2000],
            "triggering_event_id": str(triggering_event_id) if triggering_event_id else None,
        },
    ))
    # Seed a closure feedback row on auto-close so a subsequent user reopen/dismiss is a
    # legible correction pair for detection-quality review.
    _seed_closure_feedback(db, record, kind="confirm", reason_category="auto_closed")
    db.flush()
    return record.status, undo_until(now)


def suggest_counterparty_closure(
    db: Session,
    *,
    record: Commitment,
    confidence: Optional[float],
    fulfilling_evidence: Optional[str],
    artifact_id: Optional[str],
    reasoning: str,
    triggering_event_id: Optional[UUID],
) -> None:
    """Low-confidence closure suggestion → status=closure_pending_review.

    Surfaces a "Possible closure detected" card; closure fires only on Confirm. A
    7-day expiry (jobs) reverts to current if untouched. Caller commits."""
    now = _now()
    record.status = CommitmentStatus.closure_pending_review
    record.closureEngagementState = ClosureEngagementState.pending.value
    record.closureConfidence = confidence
    record.closureArtifactId = artifact_id
    record.closureReason = ClosureReason.inbound_signal_match.value
    # closureDetectionAt drives the 7-day suggestion expiry clock.
    record.closureDetectionAt = now
    if triggering_event_id is not None:
        record.triggeringEventId = triggering_event_id

    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.closure_suggested_low_confidence,
        actor="system",
        payload={
            "inbound_message_ref": artifact_id,
            "classifier_confidence": confidence,
            "fulfilling_evidence": (fulfilling_evidence or "")[:2000] or None,
            "reasoning": (reasoning or "")[:2000],
            "triggering_event_id": str(triggering_event_id) if triggering_event_id else None,
        },
    ))
    db.flush()


def confirm_counterparty_closure(
    db: Session, *, record: Commitment, actor: str, surface: Optional[str] = None,
) -> Tuple[CommitmentStatus, datetime]:
    """User confirms a closure_pending_review suggestion → close (Undo Window applies)."""
    if record.status != CommitmentStatus.closure_pending_review:
        raise ValueError("Record is not in closure_pending_review")
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.closure_suggestion_confirmed,
        actor=actor,
        payload={"surface": surface},
    ))
    return apply_counterparty_fulfillment_close(
        db,
        record=record,
        actor=actor,
        confidence=record.closureConfidence,
        fulfilling_evidence=None,
        artifact_id=record.closureArtifactId,
        reasoning="user-confirmed low-confidence closure",
        triggering_event_id=record.triggeringEventId,
    )


def dismiss_counterparty_suggestion(
    db: Session, *, record: Commitment, actor: str, surface: Optional[str] = None,
) -> CommitmentStatus:
    """User dismisses a closure_pending_review suggestion → back to current."""
    if record.status != CommitmentStatus.closure_pending_review:
        raise ValueError("Record is not in closure_pending_review")
    restored = CommitmentStatus.pending if record.acceptedAt else CommitmentStatus.detected
    record.status = restored
    record.closureEngagementState = None
    record.closureArtifactId = None
    record.closureConfidence = None
    record.closureReason = None
    record.closureDetectionAt = None
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.closure_suggestion_dismissed,
        actor=actor,
        payload={"surface": surface, "restored_status": restored.value},
    ))
    db.flush()
    return restored


def reopen_counterparty_closure(
    db: Session,
    *,
    record: Commitment,
    actor: str,
    mode: str = "undo",          # "undo" (Recently-closed) | "reject" (reopen-categorize)
    reason: Optional[str] = None,
    free_text: Optional[str] = None,
) -> CommitmentStatus:
    """Undo/reject a counterparty fulfillment close within the Undo Window.

    Restores the dependency to current, increments priorUndoCount (forces the next
    closure low), suppresses the (artifact, channel) pair, and cascades the counterparty
    record-change revert. mode="reject" records a categorized reopen (engagement
    rejected); mode="undo" records a plain undo. Caller commits."""
    from app.services.detection.completion_service import is_within_undo_window
    if not is_within_undo_window(record):
        raise ValueError("Closure is not within the Undo Window")

    artifact = record.closureArtifactId
    channel = record.closureChannel

    # Permanent suppression of the (artifact, channel) pair (mirrors user-side reopen).
    if artifact and channel:
        suppressed = list(record.closureSuppressed or [])
        entry = {"artifactId": artifact, "channel": channel}
        if entry not in suppressed:
            suppressed.append(entry)
        record.closureSuppressed = suppressed

    restored = CommitmentStatus.pending if record.acceptedAt else CommitmentStatus.detected
    record.status = restored
    record.completedAt = None
    record.closureChannel = None
    record.closureConfidence = None
    record.closureArtifactId = None
    record.closureDetectionAt = None
    record.closureVerificationAt = None
    record.closureReason = None
    record.priorUndoCount = (record.priorUndoCount or 0) + 1
    reopen_linked_task(db, record)
    record.closureEngagementState = (
        ClosureEngagementState.rejected.value if mode == "reject"
        else ClosureEngagementState.undone.value
    )

    evt = (
        CommitmentEventType.closure_rejected if mode == "reject"
        else CommitmentEventType.closure_undone_counterparty
    )
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=evt,
        actor=actor,
        payload={
            "mode": mode,
            "reason": reason,
            "free_text": (free_text or "")[:500] or None,
            "restored_status": restored.value,
            "original_artifact_id": artifact,
        },
    ))

    # Spec A closure undo cascade — revert counterparty record changes on the same artifact.
    if artifact:
        try:
            undo_counterparty_cascade(
                db, user_id=record.userId, triggering_message_id=artifact,
                source_commitment_id=record.id,
            )
        except Exception as e:
            logger.warning("counterparty_reopen_cascade_failed", commitment_id=str(record.id), error=str(e))

    db.flush()
    return restored


def expire_pending_closures(
    db: Session, *, user_id: Optional[UUID] = None, now: Optional[datetime] = None,
) -> int:
    """Spec 4 — a closure_pending_review suggestion expires after CLOSURE_PENDING_EXPIRY_DAYS
    without action: status reverts to current, follow-up eligibility resumes,
    closure_suggestion_expired logs. Prevents the dependency being trapped between a
    suppressed follow-up and an unactioned closure. Returns count expired. Caller commits."""
    now = now or _now()
    cutoff = now - timedelta(days=settings.CLOSURE_PENDING_EXPIRY_DAYS)
    q = db.query(Commitment).filter(
        Commitment.status == CommitmentStatus.closure_pending_review,
        Commitment.closureDetectionAt.isnot(None),
        Commitment.closureDetectionAt < cutoff,
    )
    if user_id is not None:
        q = q.filter(Commitment.userId == user_id)

    expired = 0
    for record in q.all():
        restored = CommitmentStatus.pending if record.acceptedAt else CommitmentStatus.detected
        record.status = restored
        record.closureEngagementState = None
        record.closureArtifactId = None
        record.closureConfidence = None
        record.closureReason = None
        record.closureDetectionAt = None
        db.add(CommitmentEventLog(
            commitmentId=record.id,
            contextId=record.primaryContextId,
            userId=record.userId,
            eventType=CommitmentEventType.closure_suggestion_expired,
            actor="system",
            payload={"restored_status": restored.value},
        ))
        expired += 1
    if expired:
        db.flush()
    return expired


def seal_counterparty_closures(
    db: Session, *, user_id: Optional[UUID] = None, now: Optional[datetime] = None,
) -> int:
    """Spec 4 — seal counterparty fulfillment closes past the Undo Window: stamp
    closureVerificationAt, promote engagement pending→confirmed, and reset the
    prior_undo_count forcing (a confirmed closure that sticks one Undo Window without an
    undo clears the forcing). Returns count sealed. Caller commits."""
    now = now or _now()
    cutoff = now - timedelta(hours=settings.UNDO_WINDOW_HOURS)
    q = db.query(Commitment).filter(
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status == CommitmentStatus.completed,
        Commitment.closureChannel == ClosureChannel.inbound_signal_match.value,
        Commitment.completedAt.isnot(None),
        Commitment.completedAt < cutoff,
        Commitment.closureVerificationAt.is_(None),
    )
    if user_id is not None:
        q = q.filter(Commitment.userId == user_id)

    sealed = 0
    for record in q.all():
        record.closureVerificationAt = now
        if record.closureEngagementState == ClosureEngagementState.pending.value:
            record.closureEngagementState = ClosureEngagementState.confirmed.value
        record.priorUndoCount = 0
        sealed += 1
    if sealed:
        db.flush()
    return sealed


# ============================================================================
# Channel 1 — explicit user action (Spec 4)
# ============================================================================

def dismiss_dependency(db: Session, *, record: Commitment, actor: str) -> CommitmentStatus:
    """Channel 1 Dismiss — close the dependency. No cascade, no new commitment."""
    now = _now()
    record.status = CommitmentStatus.dismissed
    record.dismissedAt = now
    record.closureChannel = ClosureChannel.user_action.value
    record.closureReason = ClosureReason.user_dismissed.value
    record.closureEngagementState = ClosureEngagementState.confirmed.value
    record.engagementResetAt = now
    close_linked_task(db, record, now=now)  # completed, not deleted: reversible, keeps telemetry
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.dependency_closed,
        actor=actor,
        payload={
            "closure_channel": ClosureChannel.user_action.value,
            "closure_reason": ClosureReason.user_dismissed.value,
        },
    ))
    db.flush()
    return record.status


def close_user_marked_fulfilled(db: Session, *, record: Commitment, actor: str) -> CommitmentStatus:
    """Close a dependency directly because the user marked it fulfilled (Spec 5's
    "counterparty already responded" reject). closure_reason = user_marked_fulfilled.
    No re-evaluation. Caller commits."""
    now = _now()
    record.status = CommitmentStatus.completed
    record.completedAt = now
    record.closureChannel = ClosureChannel.user_action.value
    record.closureReason = ClosureReason.user_marked_fulfilled.value
    record.closureEngagementState = ClosureEngagementState.confirmed.value
    record.closureVerificationAt = now
    close_linked_task(db, record, now=now)
    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.dependency_closed,
        actor=actor,
        payload={
            "closure_channel": ClosureChannel.user_action.value,
            "closure_reason": ClosureReason.user_marked_fulfilled.value,
        },
    ))
    db.flush()
    return record.status


def ball_transfer(
    db: Session, *, record: Commitment, actor: str, new_commitment_text: str,
) -> Commitment:
    """Channel 1 "Counterparty fulfilled, now on me" — close the dependency
    (ball_transferred_out_of_system) and create a new USER commitment linked to the
    parent context + thread. Returns the new commitment. Caller commits."""
    now = _now()
    record.status = CommitmentStatus.completed
    record.completedAt = now
    record.closureChannel = ClosureChannel.user_action.value
    record.closureReason = ClosureReason.ball_transferred_out_of_system.value
    record.closureEngagementState = ClosureEngagementState.confirmed.value
    record.closureVerificationAt = now
    close_linked_task(db, record, now=now)

    text = (new_commitment_text or "").strip() or "Follow up (counterparty fulfilled)"
    new_c = Commitment(
        id=uuid.uuid4(),
        userId=record.userId,
        primaryContextId=record.primaryContextId,
        type=CommitmentType.standard,
        direction=CommitmentDirection.made,
        explicitOrImplicit=CommitmentExplicitness.explicit,
        description=text,
        title=text[:80],
        status=CommitmentStatus.detected,
        outputClass=OutputClass.user_commitment,
        sourceType=record.sourceType,
        sourceId=record.sourceId,
        sourceThreadId=record.sourceThreadId,
        sourceRef=record.sourceRef,
        counterpartyName=record.counterpartyName,
        counterpartyEmailOrDomain=record.counterpartyEmailOrDomain,
        counterpartyKind=record.counterpartyKind,
    )
    db.add(new_c)
    db.flush()

    db.add(CommitmentEventLog(
        commitmentId=record.id,
        contextId=record.primaryContextId,
        userId=record.userId,
        eventType=CommitmentEventType.dependency_closed,
        actor=actor,
        payload={
            "closure_channel": ClosureChannel.user_action.value,
            "closure_reason": ClosureReason.ball_transferred_out_of_system.value,
            "new_user_commitment_id": str(new_c.id),
        },
    ))
    db.flush()
    return new_c


def complete_context(db: Session, *, context: Context, actor: str) -> dict:
    """Channel 1 Context completed — cascade-close every open counterparty dependency
    AND open user commitment under the context (drafts superseded once Spec 5 lands),
    close the context, and log the cascade. A single cascade undo (undo_context_completion)
    reverts the set within the Undo Window. Returns the cascade summary. Caller commits."""
    now = _now()
    cascade_id = str(uuid.uuid4())
    open_statuses = [
        CommitmentStatus.detected,
        CommitmentStatus.pending,
        CommitmentStatus.closure_pending_review,
    ]
    rows = db.query(Commitment).filter(
        Commitment.userId == context.userId,
        Commitment.primaryContextId == context.id,
        Commitment.status.in_(open_statuses),
    ).all()

    closed_deps: list[str] = []
    closed_user: list[str] = []
    for r in rows:
        prior = r.status.value
        r.status = CommitmentStatus.completed
        r.completedAt = now
        r.closureChannel = ClosureChannel.user_action.value
        r.closureReason = ClosureReason.context_completed.value
        r.closureEngagementState = ClosureEngagementState.confirmed.value
        # Tag cascade membership for the single-cascade undo (no dedicated column).
        r.closureArtifactId = f"context_cascade:{cascade_id}"
        close_linked_task(db, r, now=now)
        if r.outputClass == OutputClass.counterparty_commitment:
            closed_deps.append(str(r.id))
            _seed_closure_feedback(db, r, kind="confirm", reason_category="context_cascade_complete")
        else:
            closed_user.append(str(r.id))
        db.add(CommitmentEventLog(
            commitmentId=r.id,
            contextId=context.id,
            userId=context.userId,
            eventType=CommitmentEventType.dependency_closed,
            actor=actor,
            payload={
                "closure_channel": ClosureChannel.user_action.value,
                "closure_reason": ClosureReason.context_completed.value,
                "cascade_id": cascade_id,
                "prior_status": prior,
            },
        ))

    context.activeState = ContextActiveState.closed.value
    context.activeStateChangedAt = now
    db.add(CommitmentEventLog(
        commitmentId=None,
        contextId=context.id,
        userId=context.userId,
        eventType=CommitmentEventType.context_completion_cascaded,
        actor=actor,
        payload={
            "context_id": str(context.id),
            "cascade_id": cascade_id,
            "cascaded_closures": closed_deps,
            "cascaded_user_commitments": closed_user,
            "drafts_superseded": [],  # Follow-up drafts arrive in the Spec 5 build.
        },
    ))
    db.flush()
    return {
        "cascade_id": cascade_id,
        "context_id": str(context.id),
        "closed_dependencies": closed_deps,
        "closed_user_commitments": closed_user,
    }


def undo_context_completion(
    db: Session,
    *,
    context: Context,
    actor: str,
    cascade_id: Optional[str] = None,
    now: Optional[datetime] = None,
) -> int:
    """Single-cascade undo for a context_completed close, within the Undo Window.
    Reopens every record closed by the cascade and reactivates the context. Caller commits."""
    now = now or _now()
    cutoff = now - timedelta(hours=settings.UNDO_WINDOW_HOURS)
    q = db.query(Commitment).filter(
        Commitment.userId == context.userId,
        Commitment.primaryContextId == context.id,
        Commitment.closureReason == ClosureReason.context_completed.value,
        Commitment.status == CommitmentStatus.completed,
        Commitment.completedAt.isnot(None),
        Commitment.completedAt >= cutoff,
    )
    if cascade_id:
        q = q.filter(Commitment.closureArtifactId == f"context_cascade:{cascade_id}")

    reopened = 0
    for r in q.all():
        restored = CommitmentStatus.pending if r.acceptedAt else CommitmentStatus.detected
        r.status = restored
        r.completedAt = None
        r.closureChannel = None
        r.closureReason = None
        r.closureArtifactId = None
        r.closureEngagementState = ClosureEngagementState.undone.value
        reopen_linked_task(db, r)
        _seed_closure_feedback(db, r, kind="reopen", reason_category="context_cascade_undo")
        reopened += 1

    context.activeState = ContextActiveState.active.value
    context.activeStateChangedAt = now
    db.add(CommitmentEventLog(
        commitmentId=None,
        contextId=context.id,
        userId=context.userId,
        eventType=CommitmentEventType.context_state_changed,
        actor=actor,
        payload={
            "previous_state": "closed",
            "new_state": "active",
            "reason": "context_completion_undone",
            "cascade_id": cascade_id,
            "reopened_count": reopened,
        },
    ))
    db.flush()
    return reopened
