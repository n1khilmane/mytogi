"""Analytics fields (docs/specs/analytics): Task.originalDueDate, Task.completedFromStatus
hooks and PATCH /api/auth/me dailyCapacityHours."""
from datetime import datetime, timedelta, timezone

from app.models import TaskStatus
from tests.factories import auth_headers, make_task, make_user

D1 = datetime(2026, 11, 10, tzinfo=timezone.utc)


def test_original_due_set_on_insert_and_never_moved(db_session):
    user = make_user(db_session)
    task = make_task(db_session, user, status=TaskStatus.scheduled, dueDate=D1)
    assert task.originalDueDate == D1

    task.dueDate = D1 + timedelta(days=5)
    db_session.flush()
    assert task.originalDueDate == D1


def test_original_due_set_when_first_due_added_later(db_session):
    user = make_user(db_session)
    task = make_task(db_session, user, status=TaskStatus.scheduled)
    assert task.originalDueDate is None

    task.dueDate = D1
    db_session.flush()
    assert task.originalDueDate == D1


def test_completed_from_status_records_lane_and_clears_on_reopen(db_session):
    user = make_user(db_session)
    woo = make_task(db_session, user, status=TaskStatus.pending)
    mine = make_task(db_session, user, status=TaskStatus.needs_attention)

    woo.status = TaskStatus.completed
    mine.status = TaskStatus.completed
    db_session.flush()
    assert woo.completedFromStatus == "pending"
    assert mine.completedFromStatus == "needs_attention"

    woo.status = TaskStatus.pending
    db_session.flush()
    assert woo.completedFromStatus is None


def test_unrelated_update_keeps_completed_from_status(db_session):
    user = make_user(db_session)
    task = make_task(db_session, user, status=TaskStatus.pending)
    task.status = TaskStatus.completed
    db_session.flush()

    task.title = "Renamed"
    db_session.flush()
    assert task.completedFromStatus == "pending"


def test_patch_me_capacity_clamps_and_leaves_other_settings(client, db_session):
    user = make_user(db_session, waitingOnDefaultDueDays=3)
    headers = auth_headers(user)

    r = client.patch("/api/auth/me", json={"dailyCapacityHours": 40}, headers=headers)
    assert r.status_code == 200
    assert r.json()["dailyCapacityHours"] == 16
    assert r.json()["waitingOnDefaultDueDays"] == 3  # not sent, not changed

    r = client.patch("/api/auth/me", json={"dailyCapacityHours": None}, headers=headers)
    assert r.json()["dailyCapacityHours"] is None

    r = client.patch("/api/auth/me", json={"waitingOnDefaultDueDays": 5}, headers=headers)
    assert r.json()["waitingOnDefaultDueDays"] == 5


def test_completed_from_status_when_status_set_on_expired_task(db_session):
    """Status assigned after commit/expire with no read first: the ORM has no old value."""
    user = make_user(db_session)
    task = make_task(db_session, user, status=TaskStatus.pending)
    db_session.flush()
    db_session.expire(task)

    task.status = TaskStatus.completed
    db_session.flush()
    assert task.completedFromStatus == "pending"
