"""Context routes — deal/project/program containers."""
from typing import List
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Account, Commitment, Context, User
from app.ownership import require_owned
from app.realtime import emit_to_user
from app.schemas import ContextResponse, CreateContextRequest, UpdateContextRequest

logger = structlog.get_logger()
router = APIRouter()

CONTEXT_HEALTH_UPDATED = "context:health_updated"


@router.get("/", response_model=List[ContextResponse])
async def get_contexts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all contexts for the current user."""
    contexts = db.query(Context).filter(
        Context.userId == current_user.id
    ).order_by(desc(Context.updatedAt)).all()
    return [ContextResponse.model_validate(c) for c in contexts]


@router.get("/{context_id}", response_model=ContextResponse)
async def get_context(
    context_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get a single context."""
    context = db.query(Context).filter(
        Context.id == context_id,
        Context.userId == current_user.id,
    ).first()
    if not context:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context not found")
    return ContextResponse.model_validate(context)


@router.post("/", response_model=ContextResponse, status_code=status.HTTP_201_CREATED)
async def create_context(
    data: CreateContextRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new context (deal, project, or program)."""
    require_owned(db, Account, data.accountId, current_user.id, "Account")
    require_owned(db, Context, data.parentContextId, current_user.id, "Parent context")
    context = Context(
        userId=current_user.id,
        type=data.type,
        name=data.name,
        accountId=data.accountId,
        parentContextId=data.parentContextId,
        stage=data.stage,
    )
    db.add(context)
    db.commit()
    db.refresh(context)
    return ContextResponse.model_validate(context)


@router.patch("/{context_id}", response_model=ContextResponse)
async def update_context(
    context_id: UUID,
    data: UpdateContextRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update context fields."""
    context = db.query(Context).filter(
        Context.id == context_id,
        Context.userId == current_user.id,
    ).first()
    if not context:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context not found")

    if data.name is not None:
        context.name = data.name
    if data.stage is not None:
        context.stage = data.stage
    if data.healthScore is not None:
        context.healthScore = data.healthScore
    # Rollout 06: project deadline. An explicit null clears it (model_fields_set
    # distinguishes "absent" from "null").
    if "dueDate" in data.model_fields_set:
        context.dueDate = data.dueDate

    db.commit()
    db.refresh(context)

    await emit_to_user(str(current_user.id), CONTEXT_HEALTH_UPDATED, {
        "id": str(context.id), "healthScore": context.healthScore
    })

    return ContextResponse.model_validate(context)


@router.get("/{context_id}/health")
async def get_context_health(
    context_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get health score and commitment rollup for a context."""
    context = db.query(Context).filter(
        Context.id == context_id,
        Context.userId == current_user.id,
    ).first()
    if not context:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Context not found")

    # Count commitments by status
    counts = db.query(
        Commitment.status, func.count(Commitment.id)
    ).filter(
        Commitment.primaryContextId == context_id,
    ).group_by(Commitment.status).all()

    status_counts = {s.value: c for s, c in counts}

    return {
        "contextId": str(context.id),
        "name": context.name,
        "healthScore": context.healthScore,
        "commitments": {
            "detected": status_counts.get("detected", 0),
            "pending": status_counts.get("pending", 0),
            "completed": status_counts.get("completed", 0),
            "escalated": status_counts.get("escalated", 0),
            "dismissed": status_counts.get("dismissed", 0),
        },
    }
