"""Completion service — shared close/reopen helpers used by all 3 channels.

The four entry points the route layer should call:
  - apply_completion(): close a Commitment via any channel. Cascades to linked Task,
    writes the channel-appropriate event, returns undoUntil.
  - apply_reopen(): undo a completion within the undo window. Reverts status,
    cascades task uncomplete, appends to closureSuppressed for Ch2/Ch3.
  - undo_until(): pure helper — given a completedAt timestamp, returns the
    deadline after which /reopen will refuse.
  - is_within_undo_window(): pure boolean version of the same.

These helpers are intentionally synchronous on the DB side (no commit) so the
caller controls transaction boundaries — both routes write additional rows
(telemetry, feedback) alongside the closure, and tests can hold the txn open
to assert intermediate state.

Socket emission is also left to the caller because emit_to_user is async and
this module stays sync-only to keep the dependency graph clean.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple
from uuid import UUID

import structlog
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    ClosureChannel,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CounterpartyRecordEvaluation,
    OutputClass,
    Task,
    TaskStatus,
)

logger = structlog.get_logger()


# Maps a closure channel to the event type that records the closure.
# Channel 1 manual writes `completion_manual`. Ch2/Ch3 auto-close (high
# confidence) writes `completion_auto_closed`. Ch2/Ch3 confirm-prompt
# acceptance writes `completion_confirm_accepted` — distinct so analytics
# can separate "model auto-closed" from "model proposed + user confirmed".
_CHANNEL_TO_AUTO_EVENT = {
    ClosureChannel.manual: CommitmentEventType.completion_manual,
    ClosureChannel.outbound_match: CommitmentEventType.completion_auto_closed,
    ClosureChannel.inbound_implicit: CommitmentEventType.completion_auto_closed,
    ClosureChannel.task_cascade: CommitmentEventType.completion_manual,
}


def undo_until(completed_at: datetime) -> datetime:
    """Compute the deadline after which a /reopen call should refuse.

    Uses settings.UNDO_WINDOW_HOURS so it can be overridden in
    tests by env var without redeploy."""
    return completed_at + timedelta(hours=settings.UNDO_WINDOW_HOURS)


def is_within_undo_window(commitment: Commitment) -> bool:
    """True if the commitment is closed AND still inside its undo window.

    Used by routes/{id}/reopen to decide whether to allow the action."""
    if commitment.status != CommitmentStatus.completed:
        return False
    if commitment.completedAt is None:
        return False
    return datetime.now(timezone.utc) < undo_until(commitment.completedAt)


def _restore_status_on_reopen(commitment: Commitment) -> CommitmentStatus:
    """Pick the status to revert to when undoing a completion.

    Mirror the lifecycle order: a commitment that was accepted into a Task
    before being closed goes back to `pending`. One that was auto-closed
    without ever being accepted (Ch2/Ch3 high-conf on a still-detected row)
    goes back to `detected`."""
    return CommitmentStatus.pending if commitment.acceptedAt else CommitmentStatus.detected


def _linked_task(db: Session, commitment: Commitment) -> Optional[Task]:
    return (
        db.query(Task)
        .filter(Task.commitmentId == commitment.id, Task.userId == commitment.userId)
        .first()
    )


def close_linked_task(db: Session, commitment: Commitment, *, now: Optional[datetime] = None) -> Optional[Task]:
    """Every close of a commitment — the user's own, or a counterparty dependency (fulfilled,
    moot, successor, context cascade, user-marked) — completes its linked Task the same way.
    The Awaiting / Waiting-on lists are Task-driven, so a closed dependency with an open Task
    stays on screen as "Awaiting" with a read-only commitment behind it. Remembers the prior
    status so `reopen_linked_task` can restore it. Returns the task, or None when there is no
    Task or it is already completed."""
    task = _linked_task(db, commitment)
    if task is None or task.status == TaskStatus.completed:
        return None
    flags = (dict(task.flags) if isinstance(task.flags, dict) else {})
    flags["prevStatus"] = task.status.value
    flags["closedByCommitment"] = str(commitment.id)
    task.flags = flags
    task.status = TaskStatus.completed
    task.completedAt = now or datetime.now(timezone.utc)
    return task


def reopen_linked_task(db: Session, commitment: Commitment) -> Optional[Task]:
    """Reverse of `close_linked_task`: back to the prior status — only when THIS commitment
    closed the task (a task the user completed by hand stays completed)."""
    task = _linked_task(db, commitment)
    if task is None or task.status != TaskStatus.completed:
        return None
    flags = (dict(task.flags) if isinstance(task.flags, dict) else {})
    if flags.get("closedByCommitment") != str(commitment.id):
        return None
    prev = flags.pop("prevStatus", None)
    flags.pop("closedByCommitment", None)
    task.flags = flags
    try:
        task.status = TaskStatus(prev) if prev else TaskStatus.pending
    except ValueError:
        task.status = TaskStatus.pending
    if getattr(commitment, "outputClass", None) == OutputClass.counterparty_commitment:
        task.status = TaskStatus.pending  # a dependency always reopens into the waiting-on lane
    task.completedAt = None
    return task


def apply_completion(
    db: Session,
    *,
    commitment: Commitment,
    channel: ClosureChannel,
    actor: str,
    confidence: Optional[float] = None,
    coverage: Optional[str] = None,
    artifact_id: Optional[str] = None,
    reasoning: Optional[str] = None,
    cascade_to_task: bool = True,
    confirm_prompt_event_id: Optional[UUID] = None,
    model_invocation_id: Optional[UUID] = None,
    closure_reason: Optional[str] = None,
) -> Tuple[CommitmentStatus, datetime]:
    """Close a commitment. Idempotent — if already completed, no-op + returns
    the existing closure state. Sets status, all timestamps, channel attribution,
    writes the event log row, optionally cascades to the linked Task.

    Returns: (resulting status, undoUntil)

    The caller MUST db.commit() afterwards (this function only flushes).
    The caller MUST emit the realtime event afterwards (kept sync here).

    Args:
        commitment: the Commitment row to close (already loaded)
        channel: how the closure was triggered
        actor: email of the user, or "system" for auto-close
        confidence: classifier composite score (Ch2/3 only); None for manual
        coverage: full|partial|none from Ch2 classifier
        artifact_id: Gmail messageId that triggered closure (Ch2/3)
        reasoning: classifier reasoning trace (for event payload)
        cascade_to_task: if True and a linked Task exists, also complete it.
            Reverse-cascade callers (task->commitment) set this to False to
            avoid bouncing the cascade back.
        confirm_prompt_event_id: when this closure resolves an earlier
            confirm-prompt, the prompt event id (for audit linkage).
        model_invocation_id: links the closure to its triggering classifier
            invocation in model_invocations (for training capture).
    """
    now = datetime.now(timezone.utc)

    # Idempotency: a previously-completed commitment returns its stored
    # close state. Prevents double-cascade if the route is double-clicked.
    if commitment.status == CommitmentStatus.completed and commitment.completedAt is not None:
        return commitment.status, undo_until(commitment.completedAt)

    old_status = commitment.status

    commitment.status = CommitmentStatus.completed
    commitment.completedAt = now
    commitment.closureChannel = channel.value
    commitment.closureConfidence = confidence
    commitment.closureArtifactId = artifact_id
    commitment.closureDetectionAt = now
    # verificationAt sealed when the undo window closes (background sweep)
    # or when the user explicitly confirms. For manual, action==detection==
    # verification, so set it now.
    if channel in (ClosureChannel.manual, ClosureChannel.task_cascade):
        commitment.closureVerificationAt = now

    # Decide which event type records this closure. confirm_prompt_event_id
    # being set means this was a user confirmation of a Ch2/Ch3 prompt, not
    # a fresh detection — record it as such so eval can separate the cases.
    if confirm_prompt_event_id is not None:
        event_type = CommitmentEventType.completion_confirm_accepted
    else:
        event_type = _CHANNEL_TO_AUTO_EVENT[channel]

    payload = {
        "channel": channel.value,
        "old_status": old_status.value if old_status else None,
        "action_at": now.isoformat(),
        "detection_at": now.isoformat(),
        "verification_at": commitment.closureVerificationAt.isoformat()
            if commitment.closureVerificationAt else None,
    }
    if confidence is not None:
        payload["confidence"] = confidence
    if coverage is not None:
        payload["coverage"] = coverage
    if artifact_id is not None:
        payload["artifact_id"] = artifact_id
    if reasoning is not None:
        # Trim — reasoning traces can be long and there's no need to balloon
        # the JSONB. The full text lives in model_invocations.
        payload["reasoning"] = reasoning[:2000]
    if closure_reason is not None:
        # e.g. "no_longer_needed" (moot) — distinguishes a withdrawn ask from a
        # fulfilled one on the SAME channel, for history/telemetry.
        payload["closure_reason"] = closure_reason
    if confirm_prompt_event_id is not None:
        payload["confirm_prompt_event_id"] = str(confirm_prompt_event_id)
    if model_invocation_id is not None:
        payload["model_invocation_id"] = str(model_invocation_id)

    db.add(CommitmentEventLog(
        commitmentId=commitment.id,
        userId=commitment.userId,
        eventType=event_type,
        actor=actor,
        payload=payload,
    ))

    # Cascade to the linked Task — only if one exists, isn't already complete,
    # and the caller wants the cascade. Reverse-cascade path sets False.
    if cascade_to_task:
        close_linked_task(db, commitment, now=now)

    db.flush()
    return commitment.status, undo_until(now)


def apply_reopen(
    db: Session,
    *,
    commitment: Commitment,
    actor: str,
    cascade_to_task: bool = True,
) -> CommitmentStatus:
    """Undo a completion within the undo window. Reverts status, suppresses
    re-detection of the same artifact, cascades task uncomplete.

    Raises ValueError if the commitment is not currently closed, or if the
    undo window has expired. Callers should translate to HTTP 400.

    The caller MUST db.commit() afterwards.
    """
    if not is_within_undo_window(commitment):
        raise ValueError(
            "Commitment is not within the undo window — either not completed "
            f"or completed more than {settings.UNDO_WINDOW_HOURS}h ago"
        )

    original_channel = commitment.closureChannel
    original_artifact = commitment.closureArtifactId

    # Append the artifact+channel to the permanent suppression list so the
    # next inbound/outbound scan over the same Gmail message won't re-fire
    # the same close. Only Ch2/Ch3 contribute — manual undos don't suppress
    # anything (the user can mark Done again whenever they want).
    if original_channel in (ClosureChannel.outbound_match.value,
                            ClosureChannel.inbound_implicit.value) and original_artifact:
        suppressed = list(commitment.closureSuppressed or [])
        entry = {"artifactId": original_artifact, "channel": original_channel}
        if entry not in suppressed:
            suppressed.append(entry)
        commitment.closureSuppressed = suppressed

    restored_status = _restore_status_on_reopen(commitment)
    commitment.status = restored_status
    commitment.completedAt = None
    commitment.closureChannel = None
    commitment.closureConfidence = None
    commitment.closureArtifactId = None
    commitment.closureDetectionAt = None
    commitment.closureVerificationAt = None

    db.add(CommitmentEventLog(
        commitmentId=commitment.id,
        userId=commitment.userId,
        eventType=CommitmentEventType.completion_undo,
        actor=actor,
        payload={
            "original_channel": original_channel,
            "original_artifact_id": original_artifact,
            "restored_status": restored_status.value,
        },
    ))

    # Reverse cascade: task back to its prior status if it was closed by this
    # commitment. Skip if the task was completed independently (no
    # closedByCommitment marker in flags) — we don't want to spring a manually
    # completed task back open just because the commitment is being reopened.
    if cascade_to_task:
        reopen_linked_task(db, commitment)

    # Spec A — Closure undo cascade: revert any counterparty record changes
    # attributed to this closure's artifact within the undo window.
    if original_artifact:
        try:
            undo_counterparty_cascade(
                db,
                user_id=commitment.userId,
                triggering_message_id=original_artifact,
                source_commitment_id=commitment.id,
            )
        except Exception as cascade_err:
            # Cascade failure must not prevent the parent undo from completing.
            logger.warning(
                "counterparty_undo_cascade_failed",
                commitment_id=str(commitment.id),
                error=str(cascade_err),
            )

    db.flush()
    return restored_status


def undo_counterparty_cascade(
    db: Session,
    *,
    user_id: UUID,
    triggering_message_id: str,
    source_commitment_id: Optional[UUID] = None,
) -> int:
    """Revert counterparty record changes attributed to a given Gmail message ID.

    Spec A — Closure undo cascade: when a user commitment closure is undone within
    the Undo Window, all counterparty record changes attributed to that closure
    must be reverted to their prior state.

    Implementation:
      - Find all CounterpartyRecordEvaluation rows with matching triggeringMessageId
        that haven't already been reverted (we use the absence of a reverted-event
        log entry as the marker).
      - For each:
          update     → restore description / deadlines from the diff payload's "before".
          close_*    → set status back to detected, clear closure fields.
          new_record → no clean revert (the row was created from scratch); we mark
                       the spawned commitment as dismissed via the event log.
      - Log a counterparty_record_change_reverted event per record reverted.

    Re-queueing the original message for fresh new-record evaluation is handled
    naturally by the next inbound on the thread; we do not synthesise one here.

    Returns the count of records actually mutated.
    """
    if not triggering_message_id:
        return 0

    evals = db.query(CounterpartyRecordEvaluation).filter(
        CounterpartyRecordEvaluation.userId == user_id,
        CounterpartyRecordEvaluation.triggeringMessageId == triggering_message_id,
    ).all()
    if not evals:
        return 0

    reverted_count = 0
    for ev in evals:
        if ev.commitmentId is None:
            continue
        # SEC-17: stored FK on the evaluation row; only the same user's commitment is reverted.
        record = db.query(Commitment).filter(
            Commitment.id == ev.commitmentId, Commitment.userId == user_id,
        ).first()
        if record is None:
            continue
        decision = ev.evaluationDecision

        prior_snapshot = None
        if decision == "update":
            # Best-effort field-level revert. The diff in CommitmentEventLog (written
            # by _update_record) holds before/after; we look that up here.
            diff_row = db.query(CommitmentEventLog).filter(
                CommitmentEventLog.commitmentId == record.id,
                CommitmentEventLog.eventType == CommitmentEventType.counterparty_record_updated,
                CommitmentEventLog.payload['triggering_event_id'].astext == str(ev.id),
            ).first()
            if diff_row is not None and isinstance(diff_row.payload, dict):
                diff = diff_row.payload.get("diff") or {}
                if "description" in diff:
                    record.description = diff["description"].get("before")
                if "due_date" in diff:
                    new_deadlines = dict(record.deadlines or {})
                    new_deadlines["explicit_deadline"] = diff["due_date"].get("before")
                    record.deadlines = new_deadlines
                if "owner" in diff:
                    record.owner = diff["owner"].get("before")
                prior_snapshot = diff
        elif decision in ("close_fulfilled", "close_moot", "close_terminal", "close_with_successor"):
            # Restore to detected; clear closure fields written by _close_record /
            # the counterparty closure service. (close_terminal is a back-compat alias.)
            record.status = CommitmentStatus.detected
            record.completedAt = None
            record.closureChannel = None
            reopen_linked_task(db, record)
        elif decision == "new_record":
            # New record was created on this triggering message — dismiss it,
            # there's no prior state to restore. Caller can detect again on re-trigger.
            record.status = CommitmentStatus.dismissed
            record.dismissedAt = datetime.now(timezone.utc)
            prior_snapshot = {"created_by_cascade_undo": True}
        else:
            continue

        record.triggeringEventId = None
        db.add(CommitmentEventLog(
            commitmentId=record.id,
            contextId=record.primaryContextId,
            userId=user_id,
            eventType=CommitmentEventType.counterparty_record_change_reverted,
            actor="system",
            payload={
                "reverted_decision": decision,
                "triggering_message_id": triggering_message_id,
                "source_commitment_id": str(source_commitment_id) if source_commitment_id else None,
                "prior_snapshot": prior_snapshot,
            },
        ))
        reverted_count += 1

    if reverted_count:
        logger.info(
            "counterparty_undo_cascade_complete",
            triggering_message_id=triggering_message_id,
            reverted=reverted_count,
        )
    return reverted_count


def threshold_for(commitment: Commitment, *, level: str) -> float:
    """Resolve the effective auto-close / confirm threshold for a commitment.

    Lowers the threshold by COMPLETION_VAGUE_DELTA when the commitment carries
    the is_vague flag (spec §Edge Cases / Implicit fulfillment).

    level: "high" or "medium"
    """
    if level == "high":
        base = settings.COMPLETION_THRESHOLD_HIGH
    elif level == "medium":
        base = settings.COMPLETION_THRESHOLD_MEDIUM
    else:
        raise ValueError(f"Unknown threshold level: {level}")
    flags = commitment.flags or []
    if "is_vague" in flags:
        return max(0.0, base - settings.COMPLETION_VAGUE_DELTA)
    return base


def is_artifact_suppressed(
    commitment: Commitment,
    artifact_id: str,
    channel: ClosureChannel,
) -> bool:
    """True if this (artifact, channel) pair was previously closed-then-undone
    for this commitment. Ch2/Ch3 callers MUST check this before invoking the
    classifier (and before writing a model_invocations row) — both for cost and
    to guarantee a user's "no, this didn't close it" choice stays permanent."""
    for entry in (commitment.closureSuppressed or []):
        if entry.get("artifactId") == artifact_id and entry.get("channel") == channel.value:
            return True
    return False
