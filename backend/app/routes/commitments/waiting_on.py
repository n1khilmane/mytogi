"""Standalone + linked waiting-on creation; events + rescore."""


import uuid as uuid_mod
from datetime import datetime, timezone
from typing import List
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.feedback_helpers import derive_failure_stage, snapshot_commitment
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    EmailProcessed,
    ExecutionTelemetry,
    FeedbackType,
    OutputClass,
    SignalSourceType,
    SuggestionFeedback,
    Task,
    TaskSource,
    TaskStatus,
    User,
)
from app.realtime import emit_to_user

# Event names
from app.routes.commitments._shared import (
    COMMITMENT_STATUS_CHANGED,
    TASK_CREATED,
    _signal_source_to_task_source,
    resolve_source_thread_id,
)
from app.schemas import (
    AcceptCommitmentResponse,
    CommitmentEventLogResponse,
    CommitmentResponse,
    CreateWaitingOnRequest,
    ManualWaitingOnRequest,
    TaskResponse,
)
from app.services.intelligence.commitment_response import to_display_list
from app.utils import normalize_gmail_id

logger = structlog.get_logger()


router = APIRouter()


@router.post("/waiting-on", response_model=AcceptCommitmentResponse, status_code=status.HTTP_201_CREATED)
async def create_standalone_waiting_on(
    data: ManualWaitingOnRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Manual 'waiting on others' add (context · who · what) from the extension's WOO
    section — no parent commitment required.

    Creates an accepted `counterparty_commitment` (so it shows in the § WOO list as a
    tracked card) AND a linked Awaiting Task carrying a blocker (so it shows in the web
    Awaiting view). Mirrors the from-email manual-add, but as a counterparty/waiting-on.
    """
    from app.models import (
        CommitmentDirection,
        CommitmentType,
        CounterpartyKind,
        TaskStatus,
    )
    now = datetime.now(timezone.utc)

    action = (data.title or "").strip()
    if not action:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")
    who = (data.counterpartyName or "").strip() or None
    cp_email = (data.counterpartyEmail or "").strip() or None

    if cp_email:
        cp_domain = cp_email.split("@")[-1].lower().strip()
        own_domain = (current_user.email or "").split("@")[-1].lower().strip()
        cp_kind = CounterpartyKind.internal if cp_domain and cp_domain == own_domain else CounterpartyKind.external
    elif who:
        cp_kind = CounterpartyKind.external
    else:
        cp_kind = CounterpartyKind.sentinel

    deadlines = {"explicit_deadline": data.dueDate.isoformat()} if data.dueDate else None

    commitment = Commitment(
        userId=current_user.id,
        title=action,
        description=action,
        type=CommitmentType.standard,
        direction=CommitmentDirection.received,
        outputClass=OutputClass.counterparty_commitment,
        status=CommitmentStatus.pending,
        acceptedAt=now,
        sourceType=SignalSourceType.manual,
        sourceId=normalize_gmail_id(data.messageId),
        sourceThreadId=resolve_source_thread_id(db, current_user.id, data.messageId, data.threadId),
        dealId=data.dealId,
        counterpartyName=who,
        counterpartyEmailOrDomain=cp_email,
        counterpartyKind=cp_kind,
        deadlines=deadlines,
    )
    if deadlines:
        commitment.dateSource = "user_T3"
    db.add(commitment)
    db.flush()

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.detected,
        actor=current_user.email,
        payload={"source": "manual", "channel": "gmail_extension_woo"},
    ))

    # A manual waiting-on add means Togi missed one on this email → file the
    # counterparty_v1 false_negative dev ticket here, linked to the new record. (The
    # old client-side /feedback/false-negative call 404'd whenever the message wasn't
    # in emails_processed and the ticket silently never existed.)
    email_processed_id = None
    if commitment.sourceId:
        ep = db.query(EmailProcessed).filter(
            EmailProcessed.emailId == commitment.sourceId,
            EmailProcessed.userId == current_user.id,
        ).first()
        email_processed_id = ep.id if ep else None
    db.add(SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.false_negative,
        commitmentId=commitment.id,
        emailProcessedId=email_processed_id,
        pipeline="counterparty_v1",
        reasonCategory="manual_woo_add",
        reasonText=(
            f'Manually added waiting-on: "{action}"'
            + (f" (should have been detected on email {commitment.sourceId})" if commitment.sourceId else "")
        )[:500],
        originalSuggestion=snapshot_commitment(commitment),
        commitmentType=commitment.type,
        flags=commitment.flags,
        failureStage=derive_failure_stage("manual_woo_add"),
    ))

    # Awaiting Task with a blocker (mirrors create_waiting_on) → shows in the web Awaiting view.
    initials = "".join(w[0] for w in who.split()).upper()[:2] if who else None
    blocker = {
        "text": action,
        "personName": who,
        "personInitials": initials,
        "setAt": now.isoformat(),
    }
    max_position_row = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.status == TaskStatus.pending,
    ).order_by(desc(Task.position)).first()
    position = (max_position_row.position if max_position_row else 0) + 1

    task = Task(
        userId=current_user.id,
        commitmentId=commitment.id,
        title=action,
        status=TaskStatus.pending,
        priority=50,
        estimatedMinutes=15,
        dueDate=data.dueDate,
        reminderDate=data.reminderDate,
        source=TaskSource.email if data.messageId else None,
        sourceId=normalize_gmail_id(data.messageId),
        dealId=data.dealId,
        position=position,
        commitmentType=commitment.type,
        flags={
            "pendingSince": now.isoformat(),
            "blocker": blocker,
            "awaitingParty": "internal" if cp_kind == CounterpartyKind.internal else "external",
        },
    )
    db.add(task)
    db.flush()

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.human_action,
        actor=current_user.email,
        payload={"action": "accepted", "task_id": str(task.id), "source": "manual_woo"},
    ))
    db.add(ExecutionTelemetry(
        userId=current_user.id,
        commitmentId=commitment.id,
        taskId=task.id,
        action="commitment_accepted",
        estimatedMinutes=task.estimatedMinutes,
        priority=task.priority,
        status=task.status,
    ))

    db.commit()
    db.refresh(task)
    db.refresh(commitment)

    await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
        "id": str(commitment.id), "status": "pending", "task_id": str(task.id),
    })

    return AcceptCommitmentResponse(
        task=TaskResponse.model_validate(task),
        commitment=to_display_list(db, current_user, [commitment])[0],
    )


@router.post("/{commitment_id}/create-waiting-on", response_model=TaskResponse)
async def create_waiting_on(
    commitment_id: UUID,
    body: CreateWaitingOnRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a pending "waiting on {counterparty}" Task after a user commitment
    completes (the extension's manual "wait on them?" path).

    The Task carries a blocker (who + action) in Task.flags JSONB so it renders in
    the web Awaiting view exactly like a task paused from the dashboard. Deal/source
    context is inherited from the parent (completed) commitment. Returns the Task so
    the extension can deep-link to it via ?task={id}.
    """
    parent = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not parent:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    action = (body.title or "").strip()
    if not action:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")
    who = (body.counterpartyName or parent.counterpartyName or "").strip()

    now = datetime.now(timezone.utc)
    initials = "".join(w[0] for w in who.split()).upper()[:2] if who else None
    blocker = {
        "text": action,
        "personName": who or None,
        "personInitials": initials,
        "setAt": now.isoformat(),
    }

    max_position_row = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.status == TaskStatus.pending,
    ).order_by(desc(Task.position)).first()
    position = (max_position_row.position if max_position_row else 0) + 1

    task = Task(
        userId=current_user.id,
        title=action,
        status=TaskStatus.pending,
        priority=50,
        estimatedMinutes=parent.estimatedMinutes or 15,
        dueDate=body.dueDate,
        source=_signal_source_to_task_source(parent.sourceType),
        sourceRef=parent.sourceRef,
        sourceId=parent.sourceId,
        dealId=parent.dealId,
        position=position,
        flags={
            "pendingSince": now.isoformat(),
            "blocker": blocker,
            "awaitingParty": "external",
        },
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    await emit_to_user(
        str(current_user.id),
        TASK_CREATED,
        TaskResponse.model_validate(task).model_dump(mode="json"),
    )

    return TaskResponse.model_validate(task)


@router.get("/{commitment_id}/events", response_model=List[CommitmentEventLogResponse])
async def get_commitment_events(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get event log for a commitment."""
    events = db.query(CommitmentEventLog).filter(
        CommitmentEventLog.commitmentId == commitment_id,
        CommitmentEventLog.userId == current_user.id,
    ).order_by(desc(CommitmentEventLog.createdAt)).all()
    return [CommitmentEventLogResponse.model_validate(e) for e in events]


@router.post("/{commitment_id}/rescore", response_model=CommitmentResponse)
async def rescore_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Trigger a manual re-score for a commitment."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    # Priority scoring was removed — permanent no-op kept so any stale caller
    # gets the commitment back instead of a 404.
    return CommitmentResponse.model_validate(commitment)
