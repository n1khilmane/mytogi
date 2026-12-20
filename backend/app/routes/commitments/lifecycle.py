"""Complete, completion-prompt view/dismiss, reopen, dismiss, accept."""


import re
import uuid as uuid_mod
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import build_user_identity, get_current_user
from app.database import get_db
from app.feedback_helpers import (
    compute_suggestion_diff,
    derive_failure_stage,
    snapshot_commitment,
)
from app.models import (
    ClosureChannel,
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CompositionOrigin,
    EmailProcessed,
    ExecutionTelemetry,
    FeedbackType,
    OutputClass,
    SuggestionFeedback,
    Task,
    TaskStatus,
    User,
)
from app.realtime import emit_to_user

# Event names
from app.routes.commitments._shared import (
    COMMITMENT_COMPLETED,
    COMMITMENT_REOPENED,
    COMMITMENT_STATUS_CHANGED,
    TASK_CREATED,
    _resolve_source_processed_ids,
    _signal_source_to_task_source,
)
from app.schemas import (
    AcceptCommitmentRequest,
    AcceptCommitmentResponse,
    CommitmentCompletionResponse,
    CommitmentResponse,
    CompleteCommitmentRequest,
    DismissCommitmentRequest,
    SuccessResponse,
    TaskResponse,
)
from app.services.detection import counterparty_closure_service as closure
from app.services.detection.completion_service import (
    apply_completion,
    apply_reopen,
    close_linked_task,
    is_within_undo_window,
)
from app.services.detection.ownership_cache import (
    ownership_for_commitment,
    record_user_ownership_correction,
)
from app.services.intelligence.commitment_response import to_display_list

logger = structlog.get_logger()


router = APIRouter()


# Closure reasons a client may attach to a manual / prompt confirm. Anything else is dropped.
ALLOWED_CLOSURE_REASONS = {"completed_by_other"}


def _completion_feedback(
    db: Session,
    commitment: Commitment,
    user: User,
    *,
    feedback_type: FeedbackType,
    reason_category: Optional[str],
    reason_text: Optional[str],
    artifact_id: Optional[str] = None,
) -> SuggestionFeedback:
    """Build a completion_v1 SuggestionFeedback row (a dev ticket — lands devStatus
    open with the dashboard SLA). Links the Gmail artifact the user/classifier tied
    to the close when Togi has processed it; otherwise falls back to the
    commitment's own source so the row is still joinable."""
    email_processed_id = meeting_processed_id = None
    if artifact_id:
        ep = db.query(EmailProcessed).filter(
            EmailProcessed.emailId == artifact_id,
            EmailProcessed.userId == user.id,
        ).first()
        email_processed_id = ep.id if ep else None
    if email_processed_id is None:
        email_processed_id, meeting_processed_id = _resolve_source_processed_ids(db, commitment, user.id)
    return SuggestionFeedback(
        userId=user.id,
        feedbackType=feedback_type,
        commitmentId=commitment.id,
        emailProcessedId=email_processed_id,
        meetingProcessedId=meeting_processed_id,
        # closure_v1 = waiting-on (counterparty) closure lifecycle; completion_v1 = user
        # commitment completion. Both are "Flow: waiting on / commitments" on the dashboard.
        pipeline=(
            "closure_v1" if commitment.outputClass == OutputClass.counterparty_commitment
            else "completion_v1"
        ),
        reasonCategory=reason_category,
        reasonText=reason_text,
        originalSuggestion=snapshot_commitment(commitment),
        commitmentType=commitment.type,
        flags=commitment.flags,
        failureStage=derive_failure_stage(reason_category),
    )


@router.post("/{commitment_id}/complete", response_model=CommitmentCompletionResponse)
async def complete_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    body: Optional[CompleteCommitmentRequest] = Body(default=None),
):
    """Mark a commitment as completed via any channel.

    Default body (no payload) treats the click as a Channel 1 manual close.
    A body with channel=outbound_match / inbound_implicit is sent by the
    sidebar confirm-prompt accept path — it records the prompt acceptance
    while still routing through the same closure helper for consistency.

    The linked Task (if any) is cascaded to completed; reopen within 24h
    restores both. The response includes undoUntil so the client can render
    a time-bounded Undo affordance without polling."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    # Resolve channel from body or default. Reject unknown channel strings
    # rather than silently treating them as manual — protects against bugs in
    # the sidebar confirm-prompt accept path passing the wrong attribution.
    channel_str = (body.channel if body and body.channel else ClosureChannel.manual.value)
    try:
        channel = ClosureChannel(channel_str)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown channel: {channel_str}")

    confidence = body.confidence if body else None
    coverage = body.coverage if body else None
    artifact_id = body.artifactId if body else None

    # Partial coverage must never AUTO-close (spec §Partial Completion). But this endpoint
    # is user-initiated: a user clicking "Yes, complete" on a partial prompt is explicitly
    # asserting the commitment IS fully done, so honour it as a full manual completion
    # instead of rejecting. (The old 400 made partial prompts impossible to confirm.)
    if coverage == "partial":
        coverage = None

    closure_reason = body.closureReason if body and body.closureReason in ALLOWED_CLOSURE_REASONS else None
    if closure_reason is None and channel in (ClosureChannel.outbound_match, ClosureChannel.inbound_implicit):
        # The surfaced prompt event already carries the reason (third-party completion →
        # completed_by_other); read it there so the extension, the dashboard and any future
        # client record it without echoing it back.
        q = db.query(CommitmentEventLog).filter(
            CommitmentEventLog.commitmentId == commitment.id,
            CommitmentEventLog.userId == current_user.id,
            CommitmentEventLog.eventType.in_([
                CommitmentEventType.completion_confirm_prompted,
                CommitmentEventType.completion_partial_prompted,
            ]),
        )
        if artifact_id:
            q = q.filter(CommitmentEventLog.payload["artifact_id"].astext == artifact_id)
        prompt = q.order_by(desc(CommitmentEventLog.createdAt)).first()
        found = (prompt.payload or {}).get("closure_reason") if prompt is not None else None
        closure_reason = found if found in ALLOWED_CLOSURE_REASONS else None

    _, undo_deadline = apply_completion(
        db,
        commitment=commitment,
        channel=channel,
        actor=current_user.email,
        confidence=confidence,
        coverage=coverage,
        artifact_id=artifact_id,
        closure_reason=closure_reason,
    )
    # A waiting-on closed by the user ("Mark complete" / "Received — pick email") must
    # land in the closure state machine, not only status=completed: closure_reason =
    # user_marked_fulfilled, engagement confirmed, channel user_action (05-data-model.md
    # cardinal rule). Same helper the closure surfaces use.
    if commitment.outputClass == OutputClass.counterparty_commitment and channel == ClosureChannel.manual:
        closure.close_user_marked_fulfilled(db, record=commitment, actor=current_user.email)

    # "Already done — Togi missed this": the user attributed the close to an email
    # completion detection never acted on. File a false_negative dev ticket. The
    # picked email may not be in emails_processed (own sent reply, unscanned
    # inbound) — the ticket is filed anyway, the artifact id rides in reasonText.
    # A plain manual Done files nothing: Togi did nothing wrong.
    if body and body.reportMissed:
        db.add(_completion_feedback(
            db, commitment, current_user,
            feedback_type=FeedbackType.false_negative,
            reason_category="missed_completion",
            reason_text=(
                f"User marked done via email {artifact_id} — Togi missed the completion."
                if artifact_id else "User marked done as already completed — Togi missed the completion."
            ),
            artifact_id=artifact_id,
        ))

    db.commit()
    db.refresh(commitment)

    await emit_to_user(str(current_user.id), COMMITMENT_COMPLETED, {
        "id": str(commitment.id),
        "channel": channel.value,
        "confidence": confidence,
        "undoUntil": undo_deadline.isoformat(),
    })

    return CommitmentCompletionResponse(
        commitment=CommitmentResponse.model_validate(commitment),
        undoUntil=undo_deadline,
    )


@router.post("/{commitment_id}/completion-prompt/view", response_model=SuccessResponse)
async def view_completion_prompt(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mark a completion confirm-prompt as viewed.

    Idempotent: writes a `completion_confirm_viewed` event row only once per
    commitment (subsequent views are no-ops). The first-view timestamp seeds
    the 2-day post-view expiry — the sidebar should call this once when the
    confirm card first becomes visible to the user."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    # Idempotency: if a viewed event already exists for this commitment, no-op.
    existing = db.query(CommitmentEventLog).filter(
        CommitmentEventLog.commitmentId == commitment.id,
        CommitmentEventLog.userId == current_user.id,
        CommitmentEventLog.eventType == CommitmentEventType.completion_confirm_viewed,
    ).first()
    if existing is not None:
        return SuccessResponse()

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.completion_confirm_viewed,
        actor=current_user.email,
        payload={},
    ))
    db.commit()
    return SuccessResponse()


@router.post("/{commitment_id}/completion-prompt/dismiss", response_model=SuccessResponse)
async def dismiss_completion_prompt(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    body: Optional[Dict[str, Any]] = Body(default=None),
):
    """User rejected a Ch2/Ch3 confirm prompt — the email did NOT fulfill it.

    Writes a `completion_confirm_dismissed` event AND appends the (artifact, channel)
    pair to closureSuppressed so the next scan of the same email won't re-fire
    the same prompt. Body may optionally include `{artifactId, channel}` for the
    suppression entry; defaults are read from the most recent prompt event.
    When the body carries `{reasonCategory, reasonText}` (the sidebar's "why isn't
    this complete?" dialog) a SuggestionFeedback(reject, pipeline='completion_v1')
    row is also written for training — suppression behaviour is unchanged."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    body = body or {}
    artifact_id = body.get("artifactId")
    channel = body.get("channel")
    reason_category = body.get("reasonCategory")
    reason_text = body.get("reasonText")

    # Fall back to the most recent prompt event for this commitment when the
    # caller didn't supply explicit artifact/channel. This keeps the API
    # ergonomic (sidebar can call /dismiss with no body) while still
    # producing a precise suppression entry.
    if not artifact_id or not channel:
        prompt = db.query(CommitmentEventLog).filter(
            CommitmentEventLog.commitmentId == commitment.id,
            CommitmentEventLog.userId == current_user.id,
            CommitmentEventLog.eventType.in_([
                CommitmentEventType.completion_confirm_prompted,
                CommitmentEventType.completion_partial_prompted,
            ]),
        ).order_by(desc(CommitmentEventLog.createdAt)).first()
        if prompt is not None:
            payload = prompt.payload or {}
            artifact_id = artifact_id or payload.get("artifact_id")
            channel = channel or payload.get("channel")

    if artifact_id and channel:
        suppressed = list(commitment.closureSuppressed or [])
        entry = {"artifactId": artifact_id, "channel": channel}
        if entry not in suppressed:
            suppressed.append(entry)
        commitment.closureSuppressed = suppressed

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.completion_confirm_dismissed,
        actor=current_user.email,
        payload={
            "artifact_id": artifact_id,
            "channel": channel,
        },
    ))

    # Optional training signal: only when the user gave a "why isn't this complete?"
    # reason. Bare "No" clicks (no reason) stay suppression-only, no feedback row.
    if reason_category or reason_text:
        email_processed_id, meeting_processed_id = _resolve_source_processed_ids(
            db, commitment, current_user.id
        )
        db.add(SuggestionFeedback(
            userId=current_user.id,
            feedbackType=FeedbackType.reject,
            commitmentId=commitment.id,
            emailProcessedId=email_processed_id,
            meetingProcessedId=meeting_processed_id,
            pipeline="completion_v1",
            reasonCategory=reason_category,
            reasonText=reason_text,
            originalSuggestion=snapshot_commitment(commitment),
            commitmentType=commitment.type,
            flags=commitment.flags,
            failureStage=derive_failure_stage(reason_category),
        ))

    db.commit()
    return SuccessResponse()


@router.post("/{commitment_id}/reopen", response_model=CommitmentResponse)
async def reopen_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    body: Optional[Dict[str, Any]] = Body(default=None),
):
    """Undo a completion within the 24h undo window.

    Reverts the commitment to detected (if never accepted) or pending (if
    accepted before completion). Cascades to uncompletion of the linked Task
    when the task was closed by this commitment. For Ch2/Ch3 closures, the
    triggering (artifactId, channel) pair is permanently suppressed so a
    re-scan of the same email won't auto-close again.
    Undo feedback (SuggestionFeedback(undo, pipeline='completion_v1') = a dev
    ticket): an undone AUTO-close (Ch2/Ch3) ALWAYS files one — the classifier closed
    something the user says isn't done — with the sidebar's "why undo?" reason/text
    when given. A manual Done→Undo files one only when the caller volunteers a
    reason. The reopen/suppression logic itself is unchanged."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    if not is_within_undo_window(commitment):
        raise HTTPException(
            status_code=400,
            detail="Undo window expired or commitment not completed",
        )

    # apply_reopen nulls the closure attribution — capture it first.
    was_auto_close = commitment.closureChannel in (
        ClosureChannel.outbound_match.value, ClosureChannel.inbound_implicit.value,
    )
    original_artifact = commitment.closureArtifactId

    try:
        restored = apply_reopen(db, commitment=commitment, actor=current_user.email)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    body = body or {}
    reason_category = body.get("reasonCategory")
    reason_text = body.get("reasonText")
    if was_auto_close or reason_category or reason_text:
        db.add(_completion_feedback(
            db, commitment, current_user,
            feedback_type=FeedbackType.undo,
            reason_category=reason_category,
            reason_text=reason_text,
            artifact_id=original_artifact,
        ))

    db.commit()
    db.refresh(commitment)

    await emit_to_user(str(current_user.id), COMMITMENT_REOPENED, {
        "id": str(commitment.id),
        "status": restored.value,
    })

    return CommitmentResponse.model_validate(commitment)


_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+")


def _owner_is_user(owner_text: str, user: User, db: Session) -> Optional[bool]:
    """Does the corrected 'project owner' name the user?
    - Email addresses are EXTRACTED and compared for equality (never substring: a@x.com must
      not match ana@x.com).
    - Names match the user's full name, display name, first-name token or any nameVariations
      entry ("Anish" for "Anish Mane").
    - Text naming somebody else -> False. Empty text -> None (caller leaves the cache alone)."""
    t = (owner_text or "").strip().lower()
    if not t:
        return None
    if t in ("me", "myself", "i", "you"):
        return True
    try:
        ident = build_user_identity(user, db)
    except Exception:  # noqa: BLE001 — identity is best-effort; fall back to the User row
        ident = {}
    own_emails = {
        e.strip().lower()
        for e in [user.email, ident.get("primary_email"), *(ident.get("email_aliases") or [])]
        if e
    }
    found = _EMAIL_RE.findall(t)
    if found:
        return any(e in own_emails for e in found)
    names = set()
    for n in [user.name, ident.get("display_name"), *(ident.get("name_variations") or [])]:
        n = (n or "").strip().lower()
        if n:
            names.add(n)
            names.add(n.split()[0])
    return t in names


def _apply_ownership_correction(
    db: Session, commitment: Commitment, user: User, feedback: SuggestionFeedback,
    data: DismissCommitmentRequest,
) -> None:
    """Dismissed with a corrected project / owner — whatever dismiss reason was picked
    (Sep 2026: "Not the right project" typed as free text). Records the before→after on
    the ticket (editDiff — the dashboard already renders that shape), on the card
    (Commitment.ownership) and as a sticky user override on the context's ownership slot
    scoped to this thread / project label, so the next detection THERE honours the
    correction instead of re-guessing (owner ≠ user ⇒ a later inbound WOO on that project
    is hidden, recoverable) while the person's other projects are untouched."""
    from app.models import Context
    ctx = (
        db.query(Context).filter(
            Context.id == commitment.primaryContextId, Context.userId == commitment.userId,
        ).first()
        if commitment.primaryContextId else None
    )
    before = ownership_for_commitment(commitment) or {}
    before_project = before.get("project_label") or (ctx.name if ctx is not None else None)
    before_owner = before.get("project_owner")
    new_project = (data.correctedProject or "").strip() or None
    new_owner = (data.correctedOwner or "").strip() or None

    diff: Dict[str, Any] = {}
    if new_project and new_project != before_project:
        diff["project"] = {"before": before_project, "after": new_project}
    if new_owner and new_owner != before_owner:
        diff["projectOwner"] = {"before": before_owner, "after": new_owner}
    if not diff:
        return
    feedback.editDiff = {**(feedback.editDiff or {}), **diff}

    if ctx is None:
        return  # no cache home — the ticket still carries the correction
    user_is_owner = _owner_is_user(new_owner, user, db) if new_owner else before.get("user_is_owner")
    if not isinstance(user_is_owner, bool):
        return  # unusable owner text: never write a suppression from ambiguous input
    record_user_ownership_correction(
        ctx, commitment,
        project_label=new_project or before.get("project_label"),
        project_owner=new_owner or before_owner,
        user_is_owner=user_is_owner,
        reason=f"User correction on dismiss ({data.reasonCategory}) by {user.email}",
    )


@router.post("/{commitment_id}/dismiss", response_model=SuccessResponse)
async def dismiss_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    dismiss_data: Optional[DismissCommitmentRequest] = Body(default=None),
):
    """Dismiss a commitment, optionally with a feedback reason."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    old_status = commitment.status
    commitment.status = CommitmentStatus.dismissed
    commitment.dismissedAt = datetime.now(timezone.utc)
    if commitment.outputClass == OutputClass.counterparty_commitment:
        close_linked_task(db, commitment)  # the Task-driven waiting-on lists stop showing it

    # Event log
    event = CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.human_action,
        actor=current_user.email,
        payload={"action": "dismissed", "old_status": old_status.value},
    )
    db.add(event)

    # Resolve source processed IDs for feedback joinability (Fix 7)
    email_processed_id, meeting_processed_id = _resolve_source_processed_ids(
        db, commitment, current_user.id
    )

    # Always write a SuggestionFeedback row (mirrors legacy /api/suggestions/dismiss behavior).
    # A dismiss with NO reason and NO text is a skip ("Togi did nothing wrong") from any
    # client — extension trash, WOO/closure dialog Skip, web dashboard — so it is recorded as
    # no_dev_attention and lands pre-triaged (models/feedback.py before_insert): the row keeps
    # the calibration signal but never becomes a dev ticket.
    _reason = dismiss_data.reasonCategory if dismiss_data else None
    _text = (dismiss_data.reasonText if dismiss_data else None) or None
    if not _reason and not (_text or "").strip():
        _reason = "no_dev_attention"
    feedback = SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.dismiss,
        commitmentId=commitment.id,
        emailProcessedId=email_processed_id,
        meetingProcessedId=meeting_processed_id,
        pipeline=("counterparty_v1" if commitment.outputClass == OutputClass.counterparty_commitment else "commitment_v1"),
        reasonCategory=_reason,
        reasonText=_text,
        originalSuggestion=snapshot_commitment(commitment),
        commitmentType=commitment.type,
        flags=commitment.flags,
        failureStage=derive_failure_stage(_reason),
    )
    db.add(feedback)

    if dismiss_data and (dismiss_data.correctedProject or dismiss_data.correctedOwner):
        _apply_ownership_correction(db, commitment, current_user, feedback, dismiss_data)

    # Telemetry
    db.add(ExecutionTelemetry(
        userId=current_user.id,
        commitmentId=commitment.id,
        action="commitment_dismissed",
    ))

    # Spec A — Dismissal-prompted context check: if this was the last current
    # record on the context, surface a soft prompt asking whether the context
    # itself is still active.
    context_check_prompt: Optional[Dict[str, Any]] = None
    if commitment.primaryContextId and commitment.outputClass == OutputClass.counterparty_commitment:
        remaining = db.query(Commitment).filter(
            Commitment.userId == current_user.id,
            Commitment.primaryContextId == commitment.primaryContextId,
            Commitment.outputClass == OutputClass.counterparty_commitment,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
            Commitment.id != commitment.id,
        ).count()
        if remaining == 0:
            from app.models import Context
            ctx = db.query(Context).filter(
                Context.id == commitment.primaryContextId, Context.userId == commitment.userId,
            ).first()
            if ctx:
                context_check_prompt = {
                    "context_id": str(ctx.id),
                    "context_name": ctx.name,
                    "context_type": ctx.type.value if ctx.type else None,
                    "prompt": f"Is this {ctx.type.value if ctx.type else 'context'} still active?",
                }

    db.commit()

    await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
        "id": str(commitment.id), "status": "dismissed"
    })
    return SuccessResponse(context_check_prompt=context_check_prompt) if context_check_prompt else SuccessResponse()


@router.post("/{commitment_id}/accept", response_model=AcceptCommitmentResponse)
async def accept_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    accept_data: Optional[AcceptCommitmentRequest] = Body(default=None),
):
    """Accept a commitment and convert it into a Task.

    Sets commitment.status = pending (task is now pending action),
    creates a Task linked back to the commitment via Task.commitmentId,
    writes ExecutionTelemetry, and records an edit-diff feedback row when
    the user supplied overrides differing from the commitment's defaults.
    """
    if accept_data is None:
        accept_data = AcceptCommitmentRequest()

    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")
    if commitment.acceptedAt:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Commitment already accepted")

    derived = to_display_list(db, current_user, [commitment])[0]

    # Target Task status. Without an explicit choice a user commitment lands in the mine
    # lane (needs_attention); only a waiting-on (counterparty) row defaults to pending —
    # agendaOrder lanes key on that status (routes/tasks.agenda_lane), so the old
    # `derived.suggestedStatus` (always pending) would rank an accepted-at-# task in the
    # Waiting-on-others lane.
    task_status = accept_data.status or (
        TaskStatus.pending if commitment.outputClass == OutputClass.counterparty_commitment
        else TaskStatus.needs_attention
    )

    # Compute next position within target column
    max_position_row = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.status == task_status,
    ).order_by(desc(Task.position)).first()
    position = (max_position_row.position if max_position_row else 0) + 1

    # Create Task using overrides ?? commitment-derived values. Manual agenda
    # placement (from the overlay reorder wheel) is applied AFTER the task exists,
    # via place_task_at_agenda_rank (renumbers the agenda contiguously). Plain
    # Accept (no wheel) leaves agendaOrder NULL → the dashboard "to order" queue.
    task = Task(
        userId=current_user.id,
        commitmentId=commitment.id,
        title=accept_data.title or commitment.title or commitment.description[:80],
        description=accept_data.description or commitment.description,
        priority=(
            accept_data.priority
            if accept_data.priority is not None
            else derived.suggestedPriority
        ),
        status=task_status,
        estimatedMinutes=(
            accept_data.estimatedMinutes
            if accept_data.estimatedMinutes is not None
            else commitment.estimatedMinutes or 15
        ),
        dueDate=accept_data.dueDate or derived.suggestedDueDate,
        reminderDate=accept_data.reminderDate or commitment.reminderDate,
        notes=accept_data.notes or commitment.notes,
        link=commitment.link,
        # Area: the user's pick, else the architecture classifier's domain ("Other" is not an area).
        category=getattr(commitment, "area", None) or (commitment.domain if commitment.domain != "Other" else None),
        source=_signal_source_to_task_source(commitment.sourceType),
        sourceRef=commitment.sourceRef,
        sourceId=commitment.sourceId,
        dealId=commitment.dealId,
        position=position,
        agendaOrder=None,
        # The "why" for the dashboard "Why this task?" brain icon — the GENERATED
        # rationale (what's needed / why it matters / why now). v2.8: prefer it over
        # the source excerpt, which just echoes the email; rows detected before v2.8
        # have no rationale, so fall back to sourceText rather than a blank panel.
        contextReasoning=commitment.detectionReasoning or commitment.sourceText,
        commitmentType=commitment.type,
        flags=commitment.flags,
    )
    db.add(task)
    db.flush()

    # Accept-at-# (overlay reorder wheel): place the new task at the chosen agenda
    # rank and renumber the agenda contiguously.
    if accept_data.agendaOrder is not None:
        from app.routes.tasks import place_task_at_agenda_rank
        place_task_at_agenda_rank(db, current_user.id, task, accept_data.agendaOrder)

    # Lifecycle update
    old_status = commitment.status
    commitment.status = CommitmentStatus.pending
    commitment.acceptedAt = datetime.now(timezone.utc)

    # Telemetry
    db.add(ExecutionTelemetry(
        userId=current_user.id,
        commitmentId=commitment.id,
        taskId=task.id,
        action="commitment_accepted",
        estimatedMinutes=task.estimatedMinutes,
        priority=task.priority,
        status=task.status,
    ))

    # Edit-diff feedback (only when user supplied overrides differing from derived view)
    edit_feedback_id: Optional[UUID] = None
    try:
        override_payload = accept_data.model_dump(exclude_unset=True)
        # Diff against the display-response shape; field names line up with override keys
        edit_diff = compute_suggestion_diff(derived, override_payload)
        if edit_diff:
            email_processed_id, meeting_processed_id = _resolve_source_processed_ids(
                db, commitment, current_user.id
            )
            feedback = SuggestionFeedback(
                userId=current_user.id,
                feedbackType=FeedbackType.edit,
                commitmentId=commitment.id,
                emailProcessedId=email_processed_id,
                meetingProcessedId=meeting_processed_id,
                pipeline=("counterparty_v1" if commitment.outputClass == OutputClass.counterparty_commitment else "commitment_v1"),
                editDiff=edit_diff,
                originalSuggestion=snapshot_commitment(commitment),
                commitmentType=commitment.type,
                flags=commitment.flags,
            )
            db.add(feedback)
            db.flush()
            edit_feedback_id = feedback.id
    except Exception as e:
        logger.warning("commitment_accept_feedback_capture_failed", error=str(e), commitment_id=str(commitment_id))

    # Event log
    accept_payload: Dict[str, Any] = {
        "action": "accepted",
        "task_id": str(task.id),
        "old_status": old_status.value if old_status else None,
    }
    if edit_feedback_id is not None:
        accept_payload["feedback_id"] = str(edit_feedback_id)
        accept_payload["feedback_type"] = FeedbackType.edit.value
    # v2.2 §3.7: description acceptance rate — for composed rows, capture whether
    # the description at click moment is byte-identical to the LLM-generated text
    # we stamped into compositionMetadata.original_description at create time.
    if commitment.compositionOrigin in (CompositionOrigin.composed, CompositionOrigin.manual_merge):
        original_description = (commitment.compositionMetadata or {}).get("original_description")
        if original_description is not None:
            accept_payload["composition_origin"] = commitment.compositionOrigin.value
            accept_payload["description_byte_identical"] = (commitment.description == original_description)
    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.human_action,
        actor=current_user.email,
        payload=accept_payload,
    ))

    db.commit()
    db.refresh(task)
    db.refresh(commitment)

    # Emit Socket.IO events
    await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
        "id": str(commitment.id),
        "status": "pending",
        "task_id": str(task.id),
    })
    await emit_to_user(
        str(current_user.id),
        TASK_CREATED,
        TaskResponse.model_validate(task).model_dump(mode="json"),
    )

    return AcceptCommitmentResponse(
        task=TaskResponse.model_validate(task),
        commitment=to_display_list(db, current_user, [commitment])[0],
    )
