"""Backing commitment for hand-added tasks (UI v4 composer).

`POST /api/tasks/{id}/ensure-commitment {holder?, owedTo?, primaryContextId?}` gives a task
added on the dashboard (no detection, so no Commitment) the same backing row a detected
one has, so people and project work on it. Idempotent: an already-linked task keeps its
commitment; the optional fields are then applied to that row.

- pending task → counterparty_commitment (waiting on `holder`; blocker flags on the Task)
- otherwise    → user_commitment (`owedTo` → the card's own owedToName / owedToEmail
  columns, the same field `PATCH /commitments/{id}/people {owedTo}` writes; never the
  Gate C ownership verdict — owed-to is not project ownership)

Not behind ENABLE_UI_V14 on purpose: the composer must work with the panel flag off.
"""
import uuid as uuid_mod
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Commitment,
    CommitmentDirection,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CommitmentType,
    Context,
    CounterpartyKind,
    OutputClass,
    SignalSourceType,
    Task,
    TaskStatus,
    User,
)
from app.routes.commitments._shared import counterparty_kind_for
from app.routes.commitments.people import _person_is_user, _task_flags
from app.schemas import PersonInput

router = APIRouter()


class EnsureCommitmentRequest(BaseModel):
    holder: Optional[PersonInput] = None       # waiting on (pending tasks)
    owedTo: Optional[PersonInput] = None       # who it's for (your commitments)
    primaryContextId: Optional[UUID] = None    # initiative / project


class EnsureCommitmentResponse(BaseModel):
    taskId: UUID
    commitmentId: UUID
    created: bool


def _apply_holder(task: Task, c: Commitment, who: PersonInput, user: User, now: datetime) -> None:
    name = (who.name or "").strip() or None
    email = (who.email or "").strip() or None
    kind = counterparty_kind_for(email, name, user)
    c.counterpartyName = name
    c.counterpartyEmailOrDomain = email
    c.counterpartyKind = kind
    flags = _task_flags(task)
    task.flags = {
        **flags,
        "pendingSince": flags.get("pendingSince") or now.isoformat(),
        "blocker": {
            "text": c.title or task.title,
            "personName": name or email,
            "personInitials": "".join(w[0] for w in (name or email or "").split()).upper()[:2] or None,
            "setAt": now.isoformat(),
        },
        "awaitingParty": "internal" if kind == CounterpartyKind.internal else "external",
    }


def _apply_owed_to(db: Session, c: Commitment, who: PersonInput, user: User) -> None:
    """UI v4 "Owed to": who is waiting on this commitment of yours. Its own columns — never
    the Gate C `ownership` verdict or the context's sticky slot. You = clear."""
    me = _person_is_user(who, user, db)
    c.owedToName = None if me else ((who.name or "").strip() or None)
    c.owedToEmail = None if me else ((who.email or "").strip() or None)


@router.post("/{task_id}/ensure-commitment", response_model=EnsureCommitmentResponse)
async def ensure_commitment(
    task_id: UUID,
    body: Optional[EnsureCommitmentRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    body = body or EnsureCommitmentRequest()
    task = db.query(Task).filter(Task.id == task_id, Task.userId == current_user.id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")
    if body.primaryContextId is not None:
        ok = db.query(Context.id).filter(Context.id == body.primaryContextId, Context.userId == current_user.id).first()
        if not ok:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context not found")

    now = datetime.now(timezone.utc)
    pending = task.status == TaskStatus.pending
    c = None
    if task.commitmentId:
        c = db.query(Commitment).filter(
            Commitment.id == task.commitmentId, Commitment.userId == current_user.id,
        ).first()
    created = c is None
    if c is None:
        c = Commitment(
            userId=current_user.id,
            title=task.title,
            description=task.description or task.title,
            type=CommitmentType.standard,
            direction=CommitmentDirection.received if pending else CommitmentDirection.made,
            outputClass=OutputClass.counterparty_commitment if pending else OutputClass.user_commitment,
            status=CommitmentStatus.pending,
            acceptedAt=now,
            sourceType=SignalSourceType.manual,
            counterpartyKind=CounterpartyKind.sentinel if pending else None,
            deadlines={"explicit_deadline": task.dueDate.isoformat()} if task.dueDate else None,
            dateSource="user_T3" if task.dueDate else None,
        )
        db.add(c)
        db.flush()
        task.commitmentId = c.id
        db.add(CommitmentEventLog(
            id=uuid_mod.uuid4(),
            commitmentId=c.id,
            userId=current_user.id,
            eventType=CommitmentEventType.detected,
            actor=current_user.email,
            payload={"source": "manual", "channel": "dashboard_v4_composer", "task_id": str(task.id)},
        ))

    if body.primaryContextId is not None:
        c.primaryContextId = body.primaryContextId
    if body.holder is not None and pending:
        _apply_holder(task, c, body.holder, current_user, now)
    if body.owedTo is not None and not pending:
        _apply_owed_to(db, c, body.owedTo, current_user)

    db.commit()
    return EnsureCommitmentResponse(taskId=task.id, commitmentId=c.id, created=created)
