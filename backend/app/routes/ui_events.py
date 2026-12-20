"""UI usage events (UI v4): which dashboard buttons people actually use.

POST /api/telemetry/ui-events — a small batch of named clicks from the web dashboard,
stored as `execution_telemetry` rows with action `ui:<name>` and the props in
`telemetry_metadata`. Fire-and-forget from the client; never blocks the UI.
"""
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import ExecutionTelemetry, User

router = APIRouter()

_NAME = re.compile(r"^[a-z0-9_.:-]{1,64}$")


class UiEvent(BaseModel):
    name: str
    props: Optional[Dict[str, Any]] = None
    at: Optional[str] = None


class UiEventBatch(BaseModel):
    events: List[UiEvent] = Field(default_factory=list, max_length=50)


@router.post("/ui-events")
async def record_ui_events(
    batch: UiEventBatch,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stored = 0
    for e in batch.events:
        if not _NAME.match(e.name):
            continue
        meta = dict(e.props or {})
        if e.at:
            meta["at"] = e.at
        db.add(ExecutionTelemetry(userId=current_user.id, action=f"ui:{e.name}", telemetry_metadata=meta or None))
        stored += 1
    if stored:
        db.commit()
    return {"stored": stored}
