"""Hourly escalation (`check_follow_ups`) must not overwrite the task's detection rationale
(UI v4 feedback item 2: every overdue row read "Task requires immediate attention")."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app.models import TaskStatus
from app.services.followups.followups import check_follow_ups
from tests.factories import make_task, make_user


def test_escalation_keeps_context_reasoning(db_session):
    user = make_user(db_session)
    task = make_task(
        db_session, user,
        status=TaskStatus.not_categorized,
        dueDate=datetime.now(timezone.utc) - timedelta(days=2),
        contextReasoning="Jenna needs a yes/no before Thursday.",
    )
    db_session.commit()

    with patch("app.services.followups.followups.emit_to_user", new=AsyncMock()) as emit:
        asyncio.run(check_follow_ups(str(user.id), db_session))

    db_session.refresh(task)
    assert task.status == TaskStatus.needs_attention
    assert task.contextReasoning == "Jenna needs a yes/no before Thursday."
    # the generic text still travels on the socket event
    reason = emit.call_args_list[0].args[2]["reason"]
    assert reason.startswith("Task requires immediate attention")


def test_escalation_skips_the_waiting_on_lane(db_session):
    """A pending task is a waiting-on-others item: an overdue date must not pull it into My commitments."""
    user = make_user(db_session)
    woo = make_task(db_session, user, status=TaskStatus.pending, dueDate=datetime.now(timezone.utc) - timedelta(days=3))
    db_session.commit()

    with patch("app.services.followups.followups.emit_to_user", new=AsyncMock()):
        out = asyncio.run(check_follow_ups(str(user.id), db_session))

    db_session.refresh(woo)
    assert woo.status == TaskStatus.pending
    assert out == {"escalated": 0, "checked": 0}


def test_commitments_are_never_escalated(db_session):
    """`status=escalated` is invisible to completion / closure / follow-ups — nothing writes it."""
    from app.models import CommitmentStatus
    from tests.factories import make_commitment

    user = make_user(db_session)
    c = make_commitment(db_session, user, deadlines={"explicit_deadline": "2020-01-01T00:00:00+00:00"})
    db_session.commit()

    with patch("app.services.followups.followups.emit_to_user", new=AsyncMock()):
        asyncio.run(check_follow_ups(str(user.id), db_session))

    db_session.refresh(c)
    assert c.status == CommitmentStatus.detected
