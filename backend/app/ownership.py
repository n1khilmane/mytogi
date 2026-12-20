"""Ownership check for ids that arrive in a request body.

A body-supplied foreign key (accountId, parentContextId, primaryContextId, parentId, ...)
is attacker-chosen. Store it only after confirming the row belongs to the caller; readers
that later follow the stored FK may not re-check (security audit 2026-10-30)."""
from typing import Any, Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session


def require_owned(db: Session, model: Any, obj_id: Optional[Any], user_id: Any, label: str) -> None:
    """404 unless `obj_id` is None or a `model` row with that id owned by `user_id`."""
    if obj_id is None:
        return
    if db.query(model.id).filter(model.id == obj_id, model.userId == user_id).first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found")
