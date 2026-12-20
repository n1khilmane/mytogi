"""Only flagged edits become tickets (spec decision 003), behind FEEDBACK_EDIT_FLAG_REQUIRED."""
from uuid import uuid4

import pytest

from app.config import settings
from app.models import Commitment, CommitmentStatus, FeedbackType, SuggestionFeedback


def _h(user):
    from tests.factories import token_for
    return {"Authorization": f"Bearer {token_for(user)}"}


def _commitment(db, user):
    c = Commitment(id=uuid4(), userId=user.id, title="Send deck", description="x",
                   status=CommitmentStatus.detected)
    db.add(c)
    db.commit()
    return c


def _edit(db, user, c, fields=("owner",)):
    r = SuggestionFeedback(id=uuid4(), userId=user.id, feedbackType=FeedbackType.edit, commitmentId=c.id,
                           pipeline="commitment_v1", editDiff={f: {"before": 1, "after": 2} for f in fields})
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


@pytest.fixture
def flag_required(monkeypatch):
    monkeypatch.setattr(settings, "FEEDBACK_EDIT_FLAG_REQUIRED", True)


def test_edits_are_tickets_while_flag_not_required(db_session, test_user):
    assert _edit(db_session, test_user, _commitment(db_session, test_user)).userFlagged is True


def test_unflagged_edit_hidden_from_board_and_limits(client, db_session, test_user, flag_required):
    r = _edit(db_session, test_user, _commitment(db_session, test_user))
    assert r.userFlagged is False
    rows = client.get("/api/feedback/dashboard", headers=_h(test_user)).json()["rows"]
    assert str(r.id) not in {x["id"] for x in rows}


def test_flag_edit_makes_ticket_and_groups(client, db_session, test_user, flag_required):
    c1, c2 = _commitment(db_session, test_user), _commitment(db_session, test_user)
    e1, e2 = _edit(db_session, test_user, c1), _edit(db_session, test_user, c2)
    r = client.post("/api/feedback/flag-edit", headers=_h(test_user), json={"commitmentId": str(c1.id)})
    assert r.status_code == 200
    client.post("/api/feedback/flag-edit", headers=_h(test_user), json={"commitmentId": str(c2.id)})
    db_session.refresh(e1)
    db_session.refresh(e2)
    assert e1.userFlagged and e2.userFlagged
    assert e1.groupId is None and e2.groupId == e1.id  # same edited fields -> one ticket
    rows = client.get("/api/feedback/dashboard", headers=_h(test_user)).json()["rows"]
    t = next(x for x in rows if x["id"] == str(e1.id))
    assert t["caseCount"] == 2 and t["ticketType"] == "edited"


def test_flag_edit_different_fields_separate(client, db_session, test_user, flag_required):
    c1, c2 = _commitment(db_session, test_user), _commitment(db_session, test_user)
    _edit(db_session, test_user, c1, ("owner",))
    e2 = _edit(db_session, test_user, c2, ("owner", "title"))
    client.post("/api/feedback/flag-edit", headers=_h(test_user), json={"commitmentId": str(c1.id)})
    client.post("/api/feedback/flag-edit", headers=_h(test_user), json={"commitmentId": str(c2.id)})
    db_session.refresh(e2)
    assert e2.groupId is None


def test_flag_edit_404s(client, db_session, test_user):
    from tests.factories import make_user
    c = _commitment(db_session, test_user)
    assert client.post("/api/feedback/flag-edit", headers=_h(test_user),
                       json={"commitmentId": str(c.id)}).status_code == 404  # no edit yet
    _edit(db_session, test_user, c)
    other = make_user(db_session)
    db_session.commit()
    assert client.post("/api/feedback/flag-edit", headers=_h(other),
                       json={"commitmentId": str(c.id)}).status_code == 404  # not their commitment


def test_later_edit_does_not_merge_into_flagged_ticket(client, db_session, test_user, flag_required):
    from app.feedback_helpers import record_edit_diff
    c = _commitment(db_session, test_user)
    first = record_edit_diff(db_session, test_user, c, {"owner": {"before": "a", "after": "b"}})
    db_session.commit()
    assert client.post("/api/feedback/flag-edit", headers=_h(test_user),
                       json={"commitmentId": str(c.id)}).status_code == 200
    db_session.refresh(first)
    second = record_edit_diff(db_session, test_user, c, {"title": {"before": "x", "after": "y"}})
    db_session.commit()
    db_session.refresh(first)
    assert second.id != first.id
    assert set(first.editDiff) == {"owner"}
