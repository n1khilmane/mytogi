"""Analytics page API (UI v4) — GET /api/analytics. Spec: docs/specs/analytics/spec.md.

Read-only. 404s when ANALYTICS_API_ENABLED is off. `tz` is the viewer's IANA time zone
(the dashboard sends Intl's); unknown values fall back to UTC.
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import User
from app.services.analytics.calendar_load import meeting_hours
from app.services.analytics.metrics import build_analytics, next_work_week, resolve_tz


def _enabled() -> None:
    if not settings.ANALYTICS_API_ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(dependencies=[Depends(_enabled)])


@router.get("")
async def get_analytics(
    weeks: int = Query(4),
    tz: Optional[str] = Query(None, max_length=64),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if weeks not in (4, 8):
        raise HTTPException(status_code=422, detail="weeks must be 4 or 8")
    zone = resolve_tz(tz)
    start, end = next_work_week(zone)
    meetings = await meeting_hours(db, current_user, zone, start, end)
    return build_analytics(
        db, current_user, weeks=weeks, tz=zone,
        meeting_hours=(lambda _s, _e: meetings) if meetings is not None else None,
    )
