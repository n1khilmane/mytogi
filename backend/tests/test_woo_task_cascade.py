"""Every close of a counterparty dependency completes (or drops) its linked Task, and a reopen
restores it — the Awaiting / Waiting-on lists are Task-driven (Oct 24 bug round, ticket 3)."""
import uuid
from datetime import datetime, timezone

from app.models import CommitmentStatus, OutputClass, TaskStatus
from app.services.detection import counterparty_closure_service as ccs
from app.services.detection.counterparty_evaluator import _close_record
from tests.factories import make_commitment, make_task


def _woo(db, user, **kw):
    # An accepted waiting-on item (it has a Task): status pending, acceptedAt set.
    kw.setdefault("status", CommitmentStatus.pending)
    kw.setdefault("acceptedAt", datetime.now(timezone.utc))
    c = make_commitment(db, user, output_class=OutputClass.counterparty_commitment,
                        counterpartyName="Tobias", counterpartyEmailOrDomain="tobias@partner.example", **kw)
    t = make_task(db, user, status=TaskStatus.pending, commitment=c,
                  flags={"pendingSince": "2026-09-24T00:00:00+00:00", "blocker": {"personName": "Tobias"}})
    db.commit()
    return c, t


def test_auto_close_completes_the_task_and_reopen_restores_it(db_session, test_user):
    c, t = _woo(db_session, test_user)
    ccs.apply_counterparty_fulfillment_close(
        db_session, record=c, actor="system", confidence=0.95, fulfilling_evidence="attached is the questionnaire",
        artifact_id="msg-1", reasoning="delivered", triggering_event_id=uuid.uuid4(),
    )
    db_session.commit()
    db_session.refresh(t)
    assert t.status == TaskStatus.completed and t.completedAt is not None
    assert t.flags["prevStatus"] == "pending" and t.flags["closedByCommitment"] == str(c.id)

    ccs.reopen_counterparty_closure(db_session, record=c, actor="user@x.example")
    db_session.commit()
    db_session.refresh(t)
    assert t.status == TaskStatus.pending and t.completedAt is None
    assert "closedByCommitment" not in t.flags and "blocker" in t.flags


def test_user_marked_fulfilled_and_ball_transfer_complete_the_task(db_session, test_user):
    c, t = _woo(db_session, test_user)
    ccs.close_user_marked_fulfilled(db_session, record=c, actor="user@x.example")
    db_session.commit()
    db_session.refresh(t)
    assert t.status == TaskStatus.completed

    c2, t2 = _woo(db_session, test_user)
    ccs.ball_transfer(db_session, record=c2, actor="user@x.example", new_commitment_text="Reply to Tobias")
    db_session.commit()
    db_session.refresh(t2)
    assert t2.status == TaskStatus.completed


def test_dismissed_dependency_completes_its_task(db_session, test_user):
    """Completed, not deleted: reversible and the telemetry rows survive."""
    c, t = _woo(db_session, test_user)
    ccs.dismiss_dependency(db_session, record=c, actor="user@x.example")
    db_session.commit()
    db_session.refresh(t)
    assert c.status == CommitmentStatus.dismissed
    assert t.status == TaskStatus.completed and t.flags["closedByCommitment"] == str(c.id)


def test_generic_dismiss_route_completes_the_task(client, db_session, test_user):
    from tests.factories import auth_headers

    c, t = _woo(db_session, test_user)
    resp = client.post(f"/api/commitments/{c.id}/dismiss", headers=auth_headers(test_user))
    assert resp.status_code == 200, resp.text
    db_session.refresh(t)
    assert t.status == TaskStatus.completed


def test_ticking_the_task_marks_it_commitment_closed_and_unticking_undoes_the_dependency(client, db_session, test_user):
    """The dashboard checkbox on a waiting-on task closes the dependency; un-ticking within the
    undo window goes through the counterparty reopen (undo count, engagement state)."""
    from tests.factories import auth_headers

    c, t = _woo(db_session, test_user)
    h = auth_headers(test_user)
    assert client.post(f"/api/tasks/{t.id}/complete", headers=h).status_code == 200
    db_session.refresh(c)
    db_session.refresh(t)
    assert c.status == CommitmentStatus.completed
    assert t.status == TaskStatus.completed and t.flags["closedByCommitment"] == str(c.id)

    assert client.post(f"/api/tasks/{t.id}/complete", headers=h).status_code == 200
    db_session.refresh(c)
    db_session.refresh(t)
    assert c.status == CommitmentStatus.pending and (c.priorUndoCount or 0) == 1
    assert t.status == TaskStatus.pending and "closedByCommitment" not in t.flags


def test_evaluator_terminal_close_completes_the_task(db_session, test_user):
    c, t = _woo(db_session, test_user)
    _close_record(db_session, record=c, user_id=test_user.id, triggering_event_id=uuid.uuid4(),
                  closure_subtype="terminal", reasoning="moot")
    db_session.commit()
    db_session.refresh(t)
    assert c.status == CommitmentStatus.completed
    assert t.status == TaskStatus.completed and t.flags["closedByCommitment"] == str(c.id)


def test_hand_completed_task_is_not_reopened(db_session, test_user):
    """A task the user completed by hand is not sprung open by a commitment reopen."""
    c, t = _woo(db_session, test_user)
    t.status = TaskStatus.completed
    db_session.commit()
    ccs.apply_counterparty_fulfillment_close(
        db_session, record=c, actor="system", confidence=0.95, fulfilling_evidence="done",
        artifact_id="msg-2", reasoning="delivered", triggering_event_id=uuid.uuid4(),
    )
    ccs.reopen_counterparty_closure(db_session, record=c, actor="user@x.example")
    db_session.commit()
    db_session.refresh(t)
    assert t.status == TaskStatus.completed
