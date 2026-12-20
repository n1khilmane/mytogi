"""Follow-up checking service: hourly escalation of the user's own overdue tasks."""
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy.orm import Session

from app.models import Task, TaskStatus
from app.realtime import FOLLOWUPS_CHECKED, TASK_ESCALATED, emit_to_user

logger = structlog.get_logger()


async def check_follow_ups(user_id: str, db: Session) -> dict:
    """
    Escalate the user's own tasks that need follow-up (status → needs_attention, priority bump,
    `TASK_ESCALATED` socket event).

    Only the user's lane: a `pending` task is a waiting-on-others item (the ball is with the
    counterparty) and must not be pulled into My commitments by an overdue date. Commitments
    themselves are never escalated here — a status of `escalated` is invisible to completion
    detection, waiting-on closure and follow-up drafts, so nothing writes it any more.

    Args:
        user_id: User ID
        db: Database session

    Returns:
        Dictionary with escalation stats

    Raises:
        Exception: If checking fails
    """
    try:
        now = datetime.now(timezone.utc)
        week_ago = now - timedelta(days=7)

        # Find tasks that need follow-up:
        # 1. Tasks with due dates that have passed
        overdue_tasks = db.query(Task).filter(
            Task.userId == user_id,
            Task.status.notin_([TaskStatus.completed, TaskStatus.pending]),
            Task.dueDate <= now,
            Task.dueDate.isnot(None)
        ).all()

        # 2. High-value deals ($50k+) with no activity for 7+ days
        high_value_stale_tasks = db.query(Task).filter(
            Task.userId == user_id,
            Task.status.notin_([TaskStatus.completed, TaskStatus.pending]),
            Task.dealValue >= 50000,
            Task.updatedAt <= week_ago
        ).all()

        # Combine and deduplicate tasks
        tasks_to_escalate = {task.id: task for task in overdue_tasks + high_value_stale_tasks}
        escalated_count = 0

        for task in tasks_to_escalate.values():
            # Skip if already needs attention
            if task.status == TaskStatus.needs_attention:
                continue

            # Escalate status
            task.status = TaskStatus.needs_attention

            # Bump priority if below 50, capped at 65
            if task.priority is not None and task.priority < 50:
                task.priority = min(65, task.priority + 30)

            # Reason for the socket event only — never stored. `contextReasoning` keeps the
            # detection rationale the row shows (UI v4 feedback item 2).
            if task.dueDate and task.dueDate < now:
                reasoning = f"Task requires immediate attention: Due date has passed ({task.dueDate.strftime('%Y-%m-%d')})"
            else:
                reasoning = f"Task requires immediate attention: High-value deal (${task.dealValue:,.0f}) with no recent activity"

            # Emit Socket.IO event
            await emit_to_user(
                str(user_id),
                TASK_ESCALATED,
                {
                    "taskId": str(task.id),
                    "reason": reasoning
                }
            )

            escalated_count += 1

        db.commit()

        # Emit summary event
        await emit_to_user(
            str(user_id),
            FOLLOWUPS_CHECKED,
            {
                "escalated": escalated_count,
                "checked": len(tasks_to_escalate)
            }
        )

        logger.info(
            "Follow-ups checked",
            user_id=user_id,
            escalated=escalated_count,
            checked=len(tasks_to_escalate)
        )

        return {
            "escalated": escalated_count,
            "checked": len(tasks_to_escalate)
        }

    except Exception as e:
        logger.error("Error checking follow-ups", user_id=user_id, error=str(e))
        raise
