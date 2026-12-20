"""Draft routes — pre-commitment items the user enriches before they graduate into Tasks."""
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Draft, Task, TaskSource, TaskStatus, User
from app.realtime import emit_to_user
from app.schemas import (
    CreateDraftRequest,
    DraftResponse,
    GraduateDraftRequest,
    GraduateDraftResponse,
    SnoozeDraftRequest,
    TaskResponse,
)

logger = structlog.get_logger()
router = APIRouter()

# Event names
DRAFT_CREATED = "draft:created"
DRAFT_UPDATED = "draft:updated"
DRAFT_DELETED = "draft:deleted"
DRAFT_GRADUATED = "draft:graduated"
TASK_CREATED = "task:created"


def _default_snooze_until() -> datetime:
    """Default snooze: tomorrow at 08:00 UTC."""
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    return tomorrow.replace(hour=8, minute=0, second=0, microsecond=0)


def _parse_deal_value(s: Optional[str]) -> Optional[float]:
    """Convert UI deal-value strings ('$180K', '$1.2M', '180000') into dollars."""
    if not s:
        return None
    cleaned = str(s).strip()
    if not cleaned:
        return None
    try:
        digits = "".join(c for c in cleaned if c.isdigit() or c == ".")
        if not digits:
            return None
        num = float(digits)
    except ValueError:
        return None
    upper = cleaned.upper()
    if "M" in upper:
        return num * 1_000_000
    if "K" in upper:
        return num * 1_000
    return num


def _parse_deadline(s: Optional[str]) -> Optional[datetime]:
    """Best-effort deadline parser. Accepts weekday abbreviations (Mon..Sun) and ISO dates."""
    if not s:
        return None
    s = s.strip()
    weekday_map = {"sun": 6, "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5}
    key = s.lower()[:3]
    if key in weekday_map:
        target = weekday_map[key]
        now = datetime.now(timezone.utc)
        diff = (target - now.weekday() + 7) % 7 or 7
        return (now + timedelta(days=diff)).replace(hour=17, minute=0, second=0, microsecond=0)
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


@router.get("/", response_model=List[DraftResponse])
async def list_drafts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List active drafts (not dismissed, not graduated, not currently snoozed)."""
    now = datetime.now(timezone.utc)
    drafts = (
        db.query(Draft)
        .filter(
            Draft.userId == current_user.id,
            Draft.dismissedAt.is_(None),
            Draft.graduatedTaskId.is_(None),
        )
        .filter(or_(Draft.snoozedUntil.is_(None), Draft.snoozedUntil <= now))
        .order_by(Draft.addedAt.asc())  # oldest first — user clears the queue front-to-back
        .all()
    )
    return [DraftResponse.model_validate(d) for d in drafts]


@router.post("/", response_model=DraftResponse)
async def create_draft(
    payload: CreateDraftRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new draft. Used by AI extraction pipelines and by the user adding from the UI."""
    draft = Draft(
        id=uuid4(),
        userId=current_user.id,
        title=payload.title,
        filledFields=payload.filledFields,
        missingFields=payload.missingFields,
        isCustomerFacing=payload.isCustomerFacing,
        hasTemporalLanguage=payload.hasTemporalLanguage,
        hasExternalParty=payload.hasExternalParty,
    )
    db.add(draft)
    db.commit()
    db.refresh(draft)

    try:
        await emit_to_user(str(current_user.id), DRAFT_CREATED, {"id": str(draft.id)})
    except Exception:
        pass

    return DraftResponse.model_validate(draft)


@router.post("/{draft_id}/graduate", response_model=GraduateDraftResponse)
async def graduate_draft(
    draft_id: UUID,
    payload: GraduateDraftRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Promote a draft into a Task with the supplied score + field values."""
    draft = db.query(Draft).filter(
        Draft.id == draft_id,
        Draft.userId == current_user.id,
    ).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.dismissedAt is not None:
        raise HTTPException(status_code=400, detail="Draft already dismissed")
    if draft.graduatedTaskId is not None:
        raise HTTPException(status_code=400, detail="Draft already graduated")

    extras = payload.fieldValues or {}
    filled = draft.filledFields or {}

    # Resolve deal value: graduation extras override draft.filledFields
    deal_str = extras.get("deal") or (filled.get("deal", {}) or {}).get("value")
    deal_value = _parse_deal_value(deal_str)

    # Resolve deadline: extras override draft.filledFields
    deadline_str = extras.get("deadline") or filled.get("deadline")
    due_date = _parse_deadline(deadline_str)

    # Choose status from score band
    new_status = TaskStatus.needs_attention if payload.score >= 75 else TaskStatus.scheduled

    task = Task(
        id=uuid4(),
        userId=current_user.id,
        title=draft.title,
        description=filled.get("context") or extras.get("context"),
        priority=payload.score,
        status=new_status,
        source=TaskSource.manual,
        dealValue=deal_value,
        dueDate=due_date,
    )
    db.add(task)
    db.flush()

    draft.graduatedTaskId = task.id
    db.commit()
    db.refresh(task)
    db.refresh(draft)

    try:
        await emit_to_user(str(current_user.id), TASK_CREATED, {"id": str(task.id)})
        await emit_to_user(str(current_user.id), DRAFT_GRADUATED, {
            "id": str(draft.id),
            "taskId": str(task.id),
        })
    except Exception:
        pass

    return GraduateDraftResponse(
        task=TaskResponse.model_validate(task),
        draft=DraftResponse.model_validate(draft),
    )


@router.post("/{draft_id}/dismiss", response_model=DraftResponse)
async def dismiss_draft(
    draft_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Soft-dismiss a draft. Sets dismissedAt; the row is preserved for analytics."""
    draft = db.query(Draft).filter(
        Draft.id == draft_id,
        Draft.userId == current_user.id,
    ).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.graduatedTaskId is not None:
        raise HTTPException(status_code=400, detail="Cannot dismiss a graduated draft")

    draft.dismissedAt = datetime.now(timezone.utc)
    db.commit()
    db.refresh(draft)

    try:
        await emit_to_user(str(current_user.id), DRAFT_DELETED, {"id": str(draft.id)})
    except Exception:
        pass

    return DraftResponse.model_validate(draft)


@router.post("/{draft_id}/snooze", response_model=DraftResponse)
async def snooze_draft(
    draft_id: UUID,
    payload: Optional[SnoozeDraftRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Snooze a draft until a specific timestamp (default: tomorrow 8am UTC)."""
    draft = db.query(Draft).filter(
        Draft.id == draft_id,
        Draft.userId == current_user.id,
    ).first()
    if not draft:
        raise HTTPException(status_code=404, detail="Draft not found")
    if draft.graduatedTaskId is not None or draft.dismissedAt is not None:
        raise HTTPException(status_code=400, detail="Draft is no longer active")

    until = payload.until if (payload and payload.until) else _default_snooze_until()
    draft.snoozedUntil = until
    db.commit()
    db.refresh(draft)

    try:
        await emit_to_user(str(current_user.id), DRAFT_UPDATED, {
            "id": str(draft.id),
            "snoozedUntil": until.isoformat(),
        })
    except Exception:
        pass

    return DraftResponse.model_validate(draft)
