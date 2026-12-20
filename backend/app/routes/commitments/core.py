"""List/get/create/update commitments + snooze family (+ /from-email)."""


import uuid as uuid_mod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.feedback_helpers import record_edit_diff, snapshot_commitment
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    ExecutionTelemetry,
    OutputClass,
    SignalSourceType,
    Task,
    TaskSource,
    TaskStatus,
    User,
)
from app.ownership import require_owned
from app.realtime import emit_to_user

# Event names
from app.routes.commitments._shared import (
    COMMITMENT_DETECTED,
    COMMITMENT_STATUS_CHANGED,
    TASK_CREATED,
    resolve_source_thread_id,
)
from app.schemas import (
    AcceptCommitmentResponse,
    CommitmentDisplayResponse,
    CommitmentResponse,
    CreateCommitmentFromEmailRequest,
    CreateCommitmentRequest,
    TaskResponse,
    UpdateCommitmentRequest,
)
from app.services.intelligence.commitment_response import to_display_list
from app.utils import normalize_gmail_id

logger = structlog.get_logger()


router = APIRouter()


@router.get("/", response_model=List[CommitmentResponse])
async def get_commitments(
    status_filter: Optional[str] = Query(None, alias="status"),
    output_class_filter: Optional[str] = Query(None, alias="output_class"),
    include_all_classes: bool = Query(False, alias="include_all_classes"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all active commitments for the current user.

    v2.2: When ENABLE_COMPOSITION_V22 is true, the default filter narrows to
    output_class = user_commitment (per spec §2.3 — only user_commitment outputs
    flow to the user dashboard). Pass ?include_all_classes=true for admin/debug.
    """
    from sqlalchemy import or_
    now = datetime.now(timezone.utc)
    query = db.query(Commitment).filter(Commitment.userId == current_user.id)

    if status_filter:
        try:
            cs = CommitmentStatus(status_filter)
            query = query.filter(Commitment.status == cs)
        except ValueError:
            pass
    else:
        # Default: exclude dismissed and completed
        query = query.filter(
            Commitment.status.notin_([CommitmentStatus.completed, CommitmentStatus.dismissed])
        )

    # v2.2 output_class filter
    if output_class_filter:
        try:
            query = query.filter(Commitment.outputClass == OutputClass(output_class_filter))
        except ValueError:
            pass
    elif settings.ENABLE_COMPOSITION_V22 and not include_all_classes:
        query = query.filter(Commitment.outputClass == OutputClass.user_commitment)

    # Hide commitments still in their snooze window
    query = query.filter(or_(Commitment.snoozedUntil.is_(None), Commitment.snoozedUntil <= now))

    commitments = query.order_by(desc(Commitment.createdAt)).all()
    return [CommitmentResponse.model_validate(c) for c in commitments]


# Literal path: registered before the `/{commitment_id}` routes below so it is never read as an id.
@router.get("/display-index", response_model=List[CommitmentDisplayResponse])
async def get_commitments_display_index(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """UI v4 Waiting on others: every open commitment of the user, all output classes, in the
    card shape (taskId · project label / context name · holder · counterparty · owedTo), so
    the dashboard can group asks by initiative and name who holds them. Snoozed rows are
    skipped like the plain list; completed/dismissed rows are never included."""
    from sqlalchemy import or_
    now = datetime.now(timezone.utc)
    commitments = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.status.notin_([CommitmentStatus.completed, CommitmentStatus.dismissed]),
        or_(Commitment.snoozedUntil.is_(None), Commitment.snoozedUntil <= now),
    ).order_by(desc(Commitment.createdAt)).all()
    return to_display_list(db, current_user, commitments)


@router.post("/{commitment_id}/snooze", response_model=CommitmentResponse)
async def snooze_commitment(
    commitment_id: UUID,
    payload: Optional[Dict[str, Any]] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Snooze a commitment until a specific timestamp (default: tomorrow 8am local-equivalent UTC)."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")

    until_iso = (payload or {}).get("until") if payload else None
    if until_iso:
        try:
            until_dt = datetime.fromisoformat(until_iso.replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid 'until' timestamp")
    else:
        # Default snooze: tomorrow at 8:00 UTC
        from datetime import timedelta
        tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
        until_dt = tomorrow.replace(hour=8, minute=0, second=0, microsecond=0)

    commitment.snoozedUntil = until_dt
    db.commit()
    db.refresh(commitment)

    try:
        await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
            "id": str(commitment.id),
            "snoozedUntil": until_dt.isoformat(),
        })
    except Exception:
        pass

    return CommitmentResponse.model_validate(commitment)


@router.post("/{commitment_id}/snooze-followup", response_model=CommitmentResponse)
async def snooze_followup(
    commitment_id: UUID,
    payload: Optional[Dict[str, Any]] = Body(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Mute the follow-up nudge on a "waiting on others" commitment until a date, WITHOUT
    hiding it (unlike /snooze). Pushes nextFollowUpAt + holds any drafted follow-up so it
    drops out of "Follow up required". Body: {until: ISO, mode?: 'date'|'until_reply'}."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")
    if commitment.outputClass != OutputClass.counterparty_commitment:
        raise HTTPException(status_code=400, detail="Follow-up snooze only applies to waiting-on commitments")

    until_iso = (payload or {}).get("until")
    if not until_iso:
        raise HTTPException(status_code=400, detail="'until' timestamp is required")
    try:
        until_dt = datetime.fromisoformat(str(until_iso).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid 'until' timestamp")
    if until_dt.tzinfo is None:
        until_dt = until_dt.replace(tzinfo=timezone.utc)
    mode = str((payload or {}).get("mode") or "date")

    from app.services.followup.followup_service import snooze_followup_until
    snooze_followup_until(db, commitment=commitment, until=until_dt, actor=current_user.email, mode=mode)
    db.commit()
    db.refresh(commitment)
    return CommitmentResponse.model_validate(commitment)


@router.post("/{commitment_id}/unsnooze-followup", response_model=CommitmentResponse)
async def unsnooze_followup(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Clear a follow-up snooze so the cadence resumes now."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")
    from app.services.followup.followup_service import wake_followup
    wake_followup(db, commitment=commitment, actor=current_user.email, reason="manual_unsnooze")
    db.commit()
    db.refresh(commitment)
    return CommitmentResponse.model_validate(commitment)


@router.get("/{commitment_id}", response_model=CommitmentResponse)
async def get_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single commitment with details."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")
    return CommitmentResponse.model_validate(commitment)


@router.post("/", response_model=CommitmentResponse, status_code=status.HTTP_201_CREATED)
async def create_commitment(
    data: CreateCommitmentRequest,
    force: bool = Query(False, description="Skip duplication check (user chose 'create new' after dedup prompt)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a manual commitment.

    Spec A — Manual entry duplication check: before commit, if a current record
    on the same context exists with the same actor AND a semantically similar
    action (difflib threshold), return 409 with the existing record's ID and a
    `similarity_score`. The UI prompts "Edit existing or create new?". Pass
    `force=true` on retry to bypass the check.
    """
    import difflib

    from app.models import CommitmentDirection, CommitmentType

    primary_context_id = (
        data.primary_context_id if hasattr(data, 'primary_context_id') and data.primary_context_id is not None
        else getattr(data, 'primaryContextId', None)
    )
    require_owned(db, Context, primary_context_id, current_user.id, "Context")
    # Manual-entry actor: spec models this as the counterparty (the one being waited on).
    # CreateCommitmentRequest uses `owner` for that, which lines up with detection.
    actor = data.owner

    if not force and primary_context_id and actor and data.description:
        candidates = db.query(Commitment).filter(
            Commitment.userId == current_user.id,
            Commitment.primaryContextId == primary_context_id,
            Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        ).all()
        # Match actor on owner OR counterpartyEmailOrDomain.
        actor_norm = actor.strip().lower()
        for existing in candidates:
            ex_actor = (existing.owner or existing.counterpartyEmailOrDomain or "").strip().lower()
            if not ex_actor or ex_actor != actor_norm:
                continue
            ratio = difflib.SequenceMatcher(
                None,
                (data.description or "").lower(),
                (existing.description or "").lower(),
            ).ratio()
            if ratio >= settings.DUPLICATION_SIMILARITY_THRESHOLD:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "duplicate_dependency",
                        "message": "A similar dependency already exists. Edit existing or create new?",
                        "existing": {
                            "id": str(existing.id),
                            "title": existing.title or (existing.description[:80] if existing.description else ""),
                            "description": existing.description,
                            "owner": existing.owner,
                            "counterparty_email_or_domain": existing.counterpartyEmailOrDomain,
                            "due_date": (existing.deadlines or {}).get("explicit_deadline"),
                            "similarity_score": round(ratio, 3),
                        },
                    },
                )

    commitment = Commitment(
        userId=current_user.id,
        description=data.description,
        type=data.type or CommitmentType.standard,
        direction=data.direction or CommitmentDirection.made,
        primaryContextId=primary_context_id,
        owner=data.owner,
        recipient=data.recipient,
        deadlines=data.deadlines,
        status=CommitmentStatus.pending,
        sourceType=SignalSourceType.manual,
    )
    # Manual entry sets dateSource explicitly if a deadline was provided.
    if data.deadlines and data.deadlines.get("explicit_deadline"):
        commitment.dateSource = "user_T3"
    db.add(commitment)
    db.flush()

    # Log detection event
    event = CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.detected,
        actor=current_user.email,
        payload={"source": "manual"},
    )
    db.add(event)

    db.commit()
    db.refresh(commitment)

    await emit_to_user(str(current_user.id), COMMITMENT_DETECTED, {
        "id": str(commitment.id), "description": commitment.description
    })

    return CommitmentResponse.model_validate(commitment)


@router.post("/from-email", response_model=AcceptCommitmentResponse, status_code=status.HTTP_201_CREATED)
async def create_commitment_from_email(
    data: CreateCommitmentFromEmailRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Manual "add commitment" from the Gmail extension.

    Creates a thread-linked, counterparty-aware user_commitment that is immediately
    accepted (status=pending) with a linked Task — so it appears in the sidebar as an
    accepted commitment AND is tracked by completion/counterparty detection, exactly
    like a detected one. The counterparty is supplied by the client (pre-filled from
    the email's sender, editable); internal/external kind is derived from the domain.
    """
    from app.models import (
        CommitmentDirection,
        CommitmentType,
        CounterpartyKind,
        OutputClass,
    )
    now = datetime.now(timezone.utc)

    title = (data.title or "").strip()
    if not title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")

    # Counterparty + internal/external classification (domain vs the user's own domain).
    cp_email = (data.counterpartyEmailOrDomain or "").strip() or None
    cp_name = (data.counterpartyName or "").strip() or None
    if cp_email:
        cp_domain = cp_email.split("@")[-1].lower().strip()
        own_domain = (current_user.email or "").split("@")[-1].lower().strip()
        cp_kind = CounterpartyKind.internal if cp_domain and cp_domain == own_domain else CounterpartyKind.external
    elif cp_name:
        cp_kind = CounterpartyKind.external  # named party, no resolvable domain — treat as external
    else:
        cp_kind = CounterpartyKind.sentinel  # internal/self work, no counterparty

    deadlines = {"explicit_deadline": data.dueDate.isoformat()} if data.dueDate else None

    commitment = Commitment(
        userId=current_user.id,
        title=title,
        description=(data.description or "").strip() or title,
        type=CommitmentType.standard,
        direction=CommitmentDirection.made,
        outputClass=OutputClass.user_commitment,
        status=CommitmentStatus.pending,
        acceptedAt=now,
        sourceType=SignalSourceType.manual,
        # Normalize to the stored hex form so the manual-add reappears via
        # contextual-commitments (which normalizes the read id) AND scroll-to-source
        # works — same format as detected commitments.
        sourceId=normalize_gmail_id(data.gmailMessageId),
        sourceThreadId=resolve_source_thread_id(db, current_user.id, data.gmailMessageId, data.threadId),
        counterpartyName=cp_name,
        counterpartyEmailOrDomain=cp_email,
        counterpartyKind=cp_kind,
        estimatedMinutes=data.estimatedMinutes,
        deadlines=deadlines,
        notes=(data.notes or "").strip() or None,
        link=(data.link or "").strip() or None,
        area=(data.area or "").strip() or None,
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
        payload={"source": "manual", "channel": "gmail_extension"},
    ))

    # Build the linked Task (mirrors accept_commitment), immediately accepting it.
    derived = to_display_list(db, current_user, [commitment])[0]
    task_status = data.status or TaskStatus.needs_attention
    max_position_row = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.status == task_status,
    ).order_by(desc(Task.position)).first()
    position = (max_position_row.position if max_position_row else 0) + 1

    task = Task(
        userId=current_user.id,
        commitmentId=commitment.id,
        title=title,
        description=commitment.description,
        priority=data.priority if data.priority is not None else (derived.suggestedPriority or 50),
        status=task_status,
        estimatedMinutes=(
            data.estimatedMinutes if data.estimatedMinutes is not None
            else (commitment.estimatedMinutes or 15)
        ),
        dueDate=data.dueDate or derived.suggestedDueDate,
        reminderDate=data.reminderDate,
        source=TaskSource.email,
        sourceId=normalize_gmail_id(data.gmailMessageId),
        dealId=commitment.dealId,
        position=position,
        commitmentType=commitment.type,
        flags=commitment.flags,
        notes=(data.notes or "").strip() or None,
        link=(data.link or "").strip() or None,
        linkLabel=((data.linkLabel or "").strip() or None) if (data.link or "").strip() else None,
        category=(data.area or "").strip() or None,
    )
    db.add(task)
    db.flush()

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.human_action,
        actor=current_user.email,
        payload={"action": "accepted", "task_id": str(task.id), "source": "manual_from_email"},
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
    await emit_to_user(
        str(current_user.id), TASK_CREATED,
        TaskResponse.model_validate(task).model_dump(mode="json"),
    )

    return AcceptCommitmentResponse(
        task=TaskResponse.model_validate(task),
        commitment=to_display_list(db, current_user, [commitment])[0],
    )


@router.patch("/{commitment_id}", response_model=CommitmentResponse)
async def update_commitment(
    commitment_id: UUID,
    data: UpdateCommitmentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update commitment fields. Manual score override triggers caution if >20 points diff."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")

    old_status = commitment.status
    # Capture pre-edit state so we can record an edit-feedback row (parity with the
    # accept edit-diff) — covers user commitments AND the WOO/closure edit (item 5).
    _original_snapshot = snapshot_commitment(commitment)
    _old_title = commitment.title
    _old_description = commitment.description
    _old_estimated = commitment.estimatedMinutes
    _old_notes = commitment.notes
    _old_link = commitment.link
    _old_reminder = commitment.reminderDate
    _old_due = (commitment.deadlines or {}).get("explicit_deadline") if commitment.deadlines else None
    _old_area = commitment.area
    _old_context = commitment.primaryContextId

    if data.status is not None:
        commitment.status = data.status
    if data.title is not None:
        commitment.title = data.title.strip() or None
    if data.description is not None:
        commitment.description = data.description
    if data.deadlines is not None:
        commitment.deadlines = data.deadlines
    # Explicit null clears; an omitted key leaves the field alone (model_fields_set).
    _set = data.model_fields_set
    if "primaryContextId" in _set:
        if data.primaryContextId is not None and db.query(Context.id).filter(
            Context.id == data.primaryContextId, Context.userId == current_user.id,
        ).first() is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context not found")
        commitment.primaryContextId = data.primaryContextId
    if "estimatedMinutes" in _set:
        commitment.estimatedMinutes = data.estimatedMinutes
    if data.area is not None:
        commitment.area = data.area.strip() or None
    # Inline-edit fields (overlay card parity with the dashboard). Empty string clears
    # notes/link; dueDate maps into the deadlines JSONB so existing readers still work.
    if data.notes is not None:
        commitment.notes = data.notes or None
    if data.link is not None:
        commitment.link = (data.link.strip() or None)
    if "reminderDate" in _set:
        commitment.reminderDate = data.reminderDate
    if "dueDate" in _set:
        _dl = dict(commitment.deadlines or {})
        if data.dueDate is not None:
            _dl["explicit_deadline"] = data.dueDate.date().isoformat()
            commitment.dateSource = "user_T3"
        else:
            _dl.pop("explicit_deadline", None)
        commitment.deadlines = _dl or None

    # Log status change
    if data.status and data.status != old_status:
        event = CommitmentEventLog(
            id=uuid_mod.uuid4(),
            commitmentId=commitment.id,
            userId=current_user.id,
            eventType=CommitmentEventType.status_changed,
            actor=current_user.email,
            payload={"old_status": old_status.value, "new_status": data.status.value},
        )
        db.add(event)

    # Edit-diff feedback (parity with accept; pipeline by flow). Captures manual edits
    # to a detected/fulfilled item so detection can learn from the correction (item 5).
    _edit_diff: Dict[str, Dict[str, Any]] = {}
    if data.title is not None and commitment.title != _old_title:
        _edit_diff["title"] = {"before": _old_title, "after": commitment.title}
    if data.description is not None and commitment.description != _old_description:
        _edit_diff["description"] = {"before": _old_description, "after": commitment.description}
    if "estimatedMinutes" in _set and commitment.estimatedMinutes != _old_estimated:
        _edit_diff["estimatedMinutes"] = {"before": _old_estimated, "after": commitment.estimatedMinutes}
    if data.notes is not None and commitment.notes != _old_notes:
        _edit_diff["notes"] = {"before": _old_notes, "after": commitment.notes}
    if data.link is not None and commitment.link != _old_link:
        _edit_diff["link"] = {"before": _old_link, "after": commitment.link}
    if "reminderDate" in _set and commitment.reminderDate != _old_reminder:
        _edit_diff["reminderDate"] = {
            "before": _old_reminder.isoformat() if _old_reminder else None,
            "after": commitment.reminderDate.isoformat() if commitment.reminderDate else None,
        }
    if "dueDate" in _set:
        _new_due = (commitment.deadlines or {}).get("explicit_deadline")
        if _new_due != _old_due:
            _edit_diff["dueDate"] = {"before": _old_due, "after": _new_due}
    if data.area is not None and commitment.area != _old_area:
        _edit_diff["area"] = {"before": _old_area, "after": commitment.area}
    if "primaryContextId" in _set and commitment.primaryContextId != _old_context:
        _edit_diff["project"] = {
            "before": str(_old_context) if _old_context else None,
            "after": str(commitment.primaryContextId) if commitment.primaryContextId else None,
        }
    # Coalesced into ONE feedback row per 60-minute window (no per-field spam).
    record_edit_diff(db, current_user, commitment, _edit_diff, original_snapshot=_original_snapshot)

    # Rollout 06: once a Task exists it is the source of truth for the editable
    # fields (the dashboard edits the Task) — mirror the edit so both surfaces agree.
    if settings.ENABLE_UI_V14:
        _task = db.query(Task).filter(
            Task.userId == current_user.id,
            Task.commitmentId == commitment.id,
        ).first()
        if _task is not None:
            if data.title is not None and commitment.title:
                _task.title = commitment.title
            if data.description is not None:
                _task.description = commitment.description
            if "estimatedMinutes" in _set:
                _task.estimatedMinutes = commitment.estimatedMinutes
            if data.notes is not None:
                _task.notes = commitment.notes
            if data.link is not None:
                _task.link = commitment.link
            if "reminderDate" in _set:
                _task.reminderDate = commitment.reminderDate
            if "dueDate" in _set:
                _task.dueDate = data.dueDate
            if data.area is not None:
                _task.category = commitment.area

    db.commit()
    db.refresh(commitment)

    await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
        "id": str(commitment.id), "status": commitment.status.value
    })

    return CommitmentResponse.model_validate(commitment)
