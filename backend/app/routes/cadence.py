"""Cadence default CRUD (Prioritization v8 §3 — envisioned timeline T2).

User-level type defaults seed the per-context cadence used for date inference.
Per-account and per-context overrides take precedence at resolution time.

GET    /api/cadence-defaults              — list all user's defaults + system seed
PUT    /api/cadence-defaults/user         — bulk upsert type-level defaults
PUT    /api/cadence-defaults/account/{id} — set/update an account override
PUT    /api/cadence-defaults/context/{id} — set/update a context override
DELETE /api/cadence-defaults/{id}         — remove an override row
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Account,
    CadenceDefault,
    CadenceScope,
    Context,
    User,
)
from app.services.intelligence.cadence_resolver import (
    get_user_type_defaults,
    system_default_seed,
)

logger = structlog.get_logger()
router = APIRouter()


class CadenceTypeDefaultIn(BaseModel):
    context_type: str = Field(..., description="ContextType value or 'internal'")
    cadence_days: int = Field(..., ge=1, le=60)


class CadenceOverrideIn(BaseModel):
    cadence_days: int = Field(..., ge=1, le=60)


def _serialize(row: CadenceDefault) -> Dict[str, Any]:
    return {
        "id": str(row.id),
        "scope": row.scope,
        "scope_ref_id": str(row.scopeRefId) if row.scopeRefId else None,
        "context_type": row.contextType,
        "cadence_days": row.cadenceDays,
        "updated_at": row.updatedAt.isoformat() if row.updatedAt else None,
    }


@router.get("")
async def list_cadence_defaults(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List all cadence defaults for the user + the system seed values."""
    rows = db.query(CadenceDefault).filter(
        CadenceDefault.userId == current_user.id,
    ).order_by(CadenceDefault.scope, CadenceDefault.contextType).all()
    user_type_defaults = get_user_type_defaults(db, current_user.id)
    return {
        "system_defaults": system_default_seed(),
        "user_type_defaults": user_type_defaults,
        "overrides": [_serialize(r) for r in rows],
    }


@router.put("/user")
async def upsert_user_type_defaults(
    payload: List[CadenceTypeDefaultIn] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Bulk upsert user-level type defaults (deal/project/program/internal)."""
    if not payload:
        return {"upserted": 0}

    upserted_ids: List[str] = []
    for item in payload:
        # Try update first; if no row exists, insert. Avoid raising on the unique constraint.
        existing = db.query(CadenceDefault).filter(
            and_(
                CadenceDefault.userId == current_user.id,
                CadenceDefault.scope == CadenceScope.user.value,
                CadenceDefault.contextType == item.context_type,
                CadenceDefault.scopeRefId.is_(None),
            )
        ).first()
        if existing:
            existing.cadenceDays = item.cadence_days
            existing.updatedAt = datetime.now(timezone.utc)
            upserted_ids.append(str(existing.id))
        else:
            new_row = CadenceDefault(
                id=uuid.uuid4(),
                userId=current_user.id,
                scope=CadenceScope.user.value,
                scopeRefId=None,
                contextType=item.context_type,
                cadenceDays=item.cadence_days,
            )
            db.add(new_row)
            db.flush()
            upserted_ids.append(str(new_row.id))

    db.commit()
    return {"upserted": len(upserted_ids), "ids": upserted_ids}


@router.put("/account/{account_id}")
async def upsert_account_override(
    account_id: UUID,
    payload: CadenceOverrideIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    # Ensure the account belongs to the user.
    acc = db.query(Account).filter(
        Account.id == account_id, Account.userId == current_user.id,
    ).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")

    existing = db.query(CadenceDefault).filter(
        and_(
            CadenceDefault.userId == current_user.id,
            CadenceDefault.scope == CadenceScope.account.value,
            CadenceDefault.scopeRefId == account_id,
            CadenceDefault.contextType.is_(None),
        )
    ).first()
    if existing:
        existing.cadenceDays = payload.cadence_days
        existing.updatedAt = datetime.now(timezone.utc)
        row = existing
    else:
        row = CadenceDefault(
            id=uuid.uuid4(),
            userId=current_user.id,
            scope=CadenceScope.account.value,
            scopeRefId=account_id,
            contextType=None,
            cadenceDays=payload.cadence_days,
        )
        db.add(row)
    db.commit()
    return _serialize(row)


@router.put("/context/{context_id}")
async def upsert_context_override(
    context_id: UUID,
    payload: CadenceOverrideIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    ctx = db.query(Context).filter(
        Context.id == context_id, Context.userId == current_user.id,
    ).first()
    if not ctx:
        raise HTTPException(status_code=404, detail="Context not found")

    existing = db.query(CadenceDefault).filter(
        and_(
            CadenceDefault.userId == current_user.id,
            CadenceDefault.scope == CadenceScope.context.value,
            CadenceDefault.scopeRefId == context_id,
            CadenceDefault.contextType.is_(None),
        )
    ).first()
    if existing:
        existing.cadenceDays = payload.cadence_days
        existing.updatedAt = datetime.now(timezone.utc)
        row = existing
    else:
        row = CadenceDefault(
            id=uuid.uuid4(),
            userId=current_user.id,
            scope=CadenceScope.context.value,
            scopeRefId=context_id,
            contextType=None,
            cadenceDays=payload.cadence_days,
        )
        db.add(row)
    db.commit()
    return _serialize(row)


@router.delete("/{cadence_id}")
async def delete_override(
    cadence_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    row = db.query(CadenceDefault).filter(
        CadenceDefault.id == cadence_id, CadenceDefault.userId == current_user.id,
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="Cadence override not found")
    db.delete(row)
    db.commit()
    return {"id": str(cadence_id), "deleted": True}
