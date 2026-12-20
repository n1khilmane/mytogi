"""Daily recap routes."""
from datetime import datetime, time, timezone

import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import AISuggestion, DailyRecap, Task, User
from app.schemas import DailyRecapResponse

logger = structlog.get_logger()
router = APIRouter()


@router.get("/daily")
async def get_daily_recap(
    date: str = Query(None, description="Date in YYYY-MM-DD format"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get or create daily recap for a specific date.

    Args:
        date: Target date (defaults to today)
        current_user: Authenticated user
        db: Database session

    Returns:
        Daily recap with tasks
    """
    # Parse target date
    if date:
        target_date = datetime.strptime(date, "%Y-%m-%d")
    else:
        target_date = datetime.now(timezone.utc)

    # Get start and end of day
    start_of_day = datetime.combine(target_date.date(), time.min)
    end_of_day = datetime.combine(target_date.date(), time.max)

    # Find or create recap
    recap = db.query(DailyRecap).filter(
        DailyRecap.userId == current_user.id,
        func.date(DailyRecap.date) == target_date.date()
    ).first()

    if not recap:
        # Calculate stats
        tasks_completed = db.query(Task).filter(
            Task.userId == current_user.id,
            Task.completedAt.between(start_of_day, end_of_day)
        ).count()

        tasks_created = db.query(Task).filter(
            Task.userId == current_user.id,
            Task.createdAt.between(start_of_day, end_of_day)
        ).count()

        suggestions_accepted = db.query(AISuggestion).filter(
            AISuggestion.userId == current_user.id,
            AISuggestion.acceptedAt.between(start_of_day, end_of_day)
        ).count()

        suggestions_dismissed = db.query(AISuggestion).filter(
            AISuggestion.userId == current_user.id,
            AISuggestion.dismissedAt.between(start_of_day, end_of_day)
        ).count()

        # Calculate time spent (sum of estimated minutes for completed tasks)
        completed_tasks = db.query(Task).filter(
            Task.userId == current_user.id,
            Task.completedAt.between(start_of_day, end_of_day)
        ).all()

        time_spent = sum(task.estimatedMinutes or 0 for task in completed_tasks)

        # Create recap
        recap = DailyRecap(
            userId=current_user.id,
            date=start_of_day,
            tasksCompleted=tasks_completed,
            tasksCreated=tasks_created,
            suggestionsAccepted=suggestions_accepted,
            suggestionsDismissed=suggestions_dismissed,
            timeSpent=time_spent
        )
        db.add(recap)
        db.commit()
        db.refresh(recap)

    # Get completed tasks for the day
    tasks_completed_list = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.completedAt.between(start_of_day, end_of_day)
    ).all()

    # Get created tasks for the day
    tasks_created_list = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.createdAt.between(start_of_day, end_of_day)
    ).all()

    logger.info("Daily recap retrieved", user_id=str(current_user.id), date=target_date.date())

    # Convert to response format
    from app.schemas import TaskResponse
    return {
        **DailyRecapResponse.model_validate(recap).model_dump(mode='json'),
        "tasksCompleted": [TaskResponse.model_validate(t).model_dump(mode='json') for t in tasks_completed_list],
        "tasksCreated": [TaskResponse.model_validate(t).model_dump(mode='json') for t in tasks_created_list]
    }
