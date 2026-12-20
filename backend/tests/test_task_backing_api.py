"""POST /api/tasks/{id}/ensure-commitment — backing commitment for hand-added tasks (UI v4)."""
import pytest


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
        return all(hasattr(conftest, n) for n in ("client", "db_session", "test_user"))
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


def test_creates_user_commitment_with_owed_to_and_project(client, db_session, test_user):
    from app.models import Commitment, OutputClass, TaskSource, TaskStatus
    from tests.factories import auth_headers, make_context, make_task

    ctx = make_context(db_session, test_user, name="Fram Lab")
    task = make_task(db_session, test_user, title="Send quote", status=TaskStatus.needs_attention, source=TaskSource.manual)
    db_session.commit()

    r = client.post(
        f"/api/tasks/{task.id}/ensure-commitment",
        json={"owedTo": {"name": "Dr. Meier", "email": "meier@fram-lab.example"}, "primaryContextId": str(ctx.id)},
        headers=auth_headers(test_user),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["created"] is True
    c = db_session.query(Commitment).filter(Commitment.id == body["commitmentId"]).one()
    db_session.refresh(task)
    assert str(task.commitmentId) == body["commitmentId"]
    assert c.outputClass == OutputClass.user_commitment
    assert c.primaryContextId == ctx.id
    assert (c.owedToName, c.owedToEmail) == ("Dr. Meier", "meier@fram-lab.example")
    assert c.ownership is None  # owed-to never touches the Gate C verdict
    db_session.refresh(ctx)
    assert not (ctx.responsibilityAssessment or {}).get("ownership")  # nor the context slot

    # Idempotent: same commitment on a second call.
    r2 = client.post(f"/api/tasks/{task.id}/ensure-commitment", json={}, headers=auth_headers(test_user))
    assert r2.json() == {**body, "created": False}


def test_pending_task_gets_counterparty_commitment_and_blocker(client, db_session, test_user):
    from app.models import Commitment, OutputClass, TaskSource, TaskStatus
    from tests.factories import auth_headers, make_task

    task = make_task(db_session, test_user, title="Signed order form", status=TaskStatus.pending, source=TaskSource.manual)
    db_session.commit()

    r = client.post(
        f"/api/tasks/{task.id}/ensure-commitment",
        json={"holder": {"name": "Jane Doe", "email": "jane@acme.com"}},
        headers=auth_headers(test_user),
    )
    assert r.status_code == 200
    c = db_session.query(Commitment).filter(Commitment.id == r.json()["commitmentId"]).one()
    db_session.refresh(task)
    assert c.outputClass == OutputClass.counterparty_commitment
    assert c.counterpartyName == "Jane Doe"
    assert task.flags["blocker"]["personName"] == "Jane Doe"


def test_other_users_task_is_404(client, db_session, test_user):
    from app.models import TaskStatus
    from tests.factories import auth_headers, make_task, make_user

    other = make_user(db_session, email="other@example.com")
    task = make_task(db_session, other, status=TaskStatus.needs_attention)
    db_session.commit()
    r = client.post(f"/api/tasks/{task.id}/ensure-commitment", json={}, headers=auth_headers(test_user))
    assert r.status_code == 404
