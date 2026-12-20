"""Project Architecture read API — the three views, initiatives, manager view, shadow stats.

Read-only and invisible (404) unless ARCHITECTURE_API_ENABLED. No endpoint here writes
to a live table; nothing in the existing UI calls these. Handlers are plain `def` (sync
Session) so FastAPI runs them in its threadpool instead of blocking the event loop.
"""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import Initiative, User
from app.services.architecture.read_model import ReadModel, manager_view, shadow_stats


def _enabled() -> None:
    if not settings.ARCHITECTURE_API_ENABLED:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(dependencies=[Depends(_enabled)])


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/commitments")
def my_commitments(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """What I can act on now: held by me, open, not blocked."""
    return ReadModel(db, current_user).my_commitments(_now())


@router.get("/waiting")
def waiting_on_others(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """One item per thing I'm waiting for: what, what it unlocks, fan-out progress."""
    return ReadModel(db, current_user).waiting_on_others(_now())


@router.get("/decide")
def decide_queue(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Leader filter: my open Decide commitments with what is waiting behind each."""
    return ReadModel(db, current_user).decide_queue(_now())


@router.get("/initiatives")
def my_initiatives(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return ReadModel(db, current_user).my_initiatives(_now())


@router.get("/initiatives/{initiative_id}")
def initiative_detail(
    initiative_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    initiative = db.query(Initiative).filter(
        Initiative.id == initiative_id, Initiative.userId == current_user.id,
    ).first()
    if initiative is None:
        raise HTTPException(status_code=404, detail="Initiative not found")
    return ReadModel(db, current_user).initiative_detail(initiative, _now())


@router.get("/manager")
def manager(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Open initiatives owned by anyone who reports to me (via Reports to)."""
    return manager_view(db, current_user, _now())


@router.get("/stats")
def stats(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Shadow coverage for the current user."""
    return shadow_stats(db, current_user)
