"""Manual agenda ordering (replaces AI priority scoring).

Pure-function tests for the insert-position clamp, plus skip-guarded route
tests (run only when DB fixtures exist, mirroring tests/test_feedback.py) that
exercise accept-at-#, reorder-agenda, and the agenda list end-to-end.
"""
from uuid import uuid4

import pytest

from app.routes.tasks import clamp_agenda_position


# ── Pure: clamp_agenda_position ─────────────────────────────────────────────
class TestClampAgendaPosition:
    def test_empty_agenda_only_position_one(self):
        # No existing ordered tasks → the only valid slot is 1.
        assert clamp_agenda_position(1, 0) == 1
        assert clamp_agenda_position(5, 0) == 1
        assert clamp_agenda_position(0, 0) == 1

    def test_clamps_below_one(self):
        assert clamp_agenda_position(0, 3) == 1
        assert clamp_agenda_position(-4, 3) == 1

    def test_clamps_to_end_plus_one(self):
        # With 3 existing, you may insert at 1..4 (4 = append).
        assert clamp_agenda_position(4, 3) == 4
        assert clamp_agenda_position(99, 3) == 4

    def test_in_range_passthrough(self):
        assert clamp_agenda_position(1, 3) == 1
        assert clamp_agenda_position(2, 3) == 2
        assert clamp_agenda_position(3, 3) == 3


class TestAgendaLanes:
    """Pending (waiting on others) and non-pending tasks rank in separate lanes."""

    def test_lane_by_status(self):
        from app.models import TaskStatus
        from app.routes.tasks import AGENDA_LANE_MINE, AGENDA_LANE_WOO, agenda_lane
        assert agenda_lane(TaskStatus.pending) == AGENDA_LANE_WOO
        for st in (TaskStatus.not_categorized, TaskStatus.needs_attention, TaskStatus.scheduled):
            assert agenda_lane(st) == AGENDA_LANE_MINE

    def test_lane_change_drops_rank(self):
        from app.models import TaskStatus
        from app.routes.tasks import agenda_order_after_status_change as f
        assert f(TaskStatus.needs_attention, TaskStatus.pending, 3) is None
        assert f(TaskStatus.pending, TaskStatus.needs_attention, 2) is None

    def test_same_lane_or_completion_keeps_rank(self):
        from app.models import TaskStatus
        from app.routes.tasks import agenda_order_after_status_change as f
        assert f(TaskStatus.not_categorized, TaskStatus.needs_attention, 4) == 4
        assert f(TaskStatus.pending, TaskStatus.completed, 2) == 2
        assert f(TaskStatus.completed, TaskStatus.pending, 2) == 2


# ── Route-level (skip when DB fixtures absent) ──────────────────────────────
def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


_ROUTE_TESTS_SKIP = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


@_ROUTE_TESTS_SKIP
class TestAgendaRoutes:
    def _task(self, db_session, test_user, title, agenda_order, status=None):
        from app.models import Task, TaskStatus
        # The ranked agenda excludes pending (awaiting lane) and completed —
        # see _agenda_base_query in app/routes/tasks.py.
        t = Task(
            id=uuid4(), userId=test_user.id, title=title,
            status=status or TaskStatus.needs_attention, position=0, agendaOrder=agenda_order,
        )
        db_session.add(t)
        db_session.commit()
        return t

    def test_accept_at_position_shifts_neighbors(self, client, db_session, test_user):
        from app.models import Commitment, CommitmentStatus, Task
        from tests.factories import token_for
        a = self._task(db_session, test_user, "A", 1)
        b = self._task(db_session, test_user, "B", 2)
        c = Commitment(id=uuid4(), userId=test_user.id, title="New", description="x",
                       status=CommitmentStatus.detected)
        db_session.add(c)
        db_session.commit()

        token = token_for(test_user)
        resp = client.post(f"/api/commitments/{c.id}/accept",
                           headers={"Authorization": f"Bearer {token}"},
                           json={"agendaOrder": 2})
        assert resp.status_code == 200
        db_session.refresh(a)
        db_session.refresh(b)
        new_task = db_session.query(Task).filter(Task.commitmentId == c.id).one()
        assert a.agendaOrder == 1        # unchanged
        assert new_task.agendaOrder == 2  # inserted
        assert b.agendaOrder == 3         # shifted down

    def test_accept_defaults_to_the_lane_of_its_class(self, client, db_session, test_user):
        """No explicit status: a user commitment becomes needs_attention (mine lane), a
        waiting-on row pending (WOO lane). Agenda lanes key on that status."""
        from app.models import Commitment, CommitmentStatus, OutputClass, Task, TaskStatus
        from tests.factories import token_for
        token = token_for(test_user)
        mine = Commitment(id=uuid4(), userId=test_user.id, title="Mine", description="x",
                          status=CommitmentStatus.detected)
        woo = Commitment(id=uuid4(), userId=test_user.id, title="Theirs", description="x",
                         status=CommitmentStatus.detected, outputClass=OutputClass.counterparty_commitment)
        db_session.add_all([mine, woo])
        db_session.commit()
        for c in (mine, woo):
            resp = client.post(f"/api/commitments/{c.id}/accept",
                               headers={"Authorization": f"Bearer {token}"}, json={})
            assert resp.status_code == 200, resp.text
        assert db_session.query(Task).filter(Task.commitmentId == mine.id).one().status == TaskStatus.needs_attention
        assert db_session.query(Task).filter(Task.commitmentId == woo.id).one().status == TaskStatus.pending

    def test_plain_accept_is_unordered(self, client, db_session, test_user):
        from app.models import Commitment, CommitmentStatus, Task
        from tests.factories import token_for
        c = Commitment(id=uuid4(), userId=test_user.id, title="New", description="x",
                       status=CommitmentStatus.detected)
        db_session.add(c)
        db_session.commit()
        token = token_for(test_user)
        resp = client.post(f"/api/commitments/{c.id}/accept",
                           headers={"Authorization": f"Bearer {token}"}, json={})
        assert resp.status_code == 200
        new_task = db_session.query(Task).filter(Task.commitmentId == c.id).one()
        assert new_task.agendaOrder is None  # → dashboard "to order" queue

    def test_reorder_agenda_renumbers(self, client, db_session, test_user):
        from tests.factories import token_for
        a = self._task(db_session, test_user, "A", 1)
        b = self._task(db_session, test_user, "B", 2)
        token = token_for(test_user)
        resp = client.post("/api/tasks/reorder-agenda",
                           headers={"Authorization": f"Bearer {token}"},
                           json={"orderedTaskIds": [str(b.id), str(a.id)]})
        assert resp.status_code == 200
        db_session.refresh(a)
        db_session.refresh(b)
        assert b.agendaOrder == 1
        assert a.agendaOrder == 2

    def test_get_agenda_ordered(self, client, db_session, test_user):
        from tests.factories import token_for
        self._task(db_session, test_user, "second", 2)
        self._task(db_session, test_user, "first", 1)
        token = token_for(test_user)
        resp = client.get("/api/tasks/agenda", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 200
        titles = [row["title"] for row in resp.json()]
        assert titles == ["first", "second"]

    def test_woo_lane_ranks_independently(self, client, db_session, test_user):
        from app.models import TaskStatus
        from tests.factories import token_for
        mine_a = self._task(db_session, test_user, "mine A", 1)
        mine_b = self._task(db_session, test_user, "mine B", 2)
        woo_a = self._task(db_session, test_user, "woo A", 1, TaskStatus.pending)
        woo_new = self._task(db_session, test_user, "woo new", None, TaskStatus.pending)
        token = token_for(test_user)
        resp = client.post(f"/api/tasks/{woo_new.id}/agenda-position",
                           headers={"Authorization": f"Bearer {token}"}, json={"position": 1})
        assert resp.status_code == 200
        for t in (mine_a, mine_b, woo_a, woo_new):
            db_session.refresh(t)
        assert (woo_new.agendaOrder, woo_a.agendaOrder) == (1, 2)
        assert (mine_a.agendaOrder, mine_b.agendaOrder) == (1, 2)  # mine lane untouched

    def test_status_change_across_lanes_clears_rank(self, client, db_session, test_user):
        from tests.factories import token_for
        t = self._task(db_session, test_user, "mine A", 1)
        token = token_for(test_user)
        resp = client.patch(f"/api/tasks/{t.id}", headers={"Authorization": f"Bearer {token}"},
                            json={"status": "pending"})
        assert resp.status_code == 200
        db_session.refresh(t)
        assert t.agendaOrder is None
