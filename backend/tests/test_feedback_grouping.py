"""Grouping duplicate implicit feedback into one ticket (spec decision 004)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.models import FeedbackType, SuggestionFeedback


def _h(user):
    from tests.factories import token_for
    return {"Authorization": f"Bearer {token_for(user)}"}


def _row(db, user, kind=FeedbackType.dismiss, reason="not_mine", pipeline="commitment_v1", **kw):
    r = SuggestionFeedback(id=uuid4(), userId=user.id, feedbackType=kind, reasonCategory=reason,
                           pipeline=pipeline, **kw)
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


class TestGroupingOnInsert:
    def test_same_reason_joins_oldest_open_ticket(self, db_session, test_user):
        first = _row(db_session, test_user)
        second = _row(db_session, test_user, kind=FeedbackType.reject)  # dismiss family
        assert first.groupId is None
        assert second.groupId == first.id

    def test_keys_that_do_not_group(self, db_session, test_user):
        base = _row(db_session, test_user)
        assert _row(db_session, test_user, reason="spam").groupId is None
        assert _row(db_session, test_user, pipeline="counterparty_v1").groupId is None
        assert _row(db_session, test_user, reason="other").groupId is None
        assert _row(db_session, test_user, reason=None).groupId is None
        assert _row(db_session, test_user, kind=FeedbackType.false_negative).groupId is None
        assert base.groupId is None

    def test_closed_ticket_starts_a_new_one(self, db_session, test_user):
        old = _row(db_session, test_user)
        old.devStatus = "done"
        old.resolutionNote = "fixed"
        db_session.commit()
        assert _row(db_session, test_user).groupId is None

    def test_auto_archived_rows_never_group(self, db_session, test_user):
        _row(db_session, test_user, reason="no_dev_attention")
        r = _row(db_session, test_user, reason="no_dev_attention")
        assert r.devStatus == "archived"
        assert r.groupId is None

    def test_unflagged_edits_never_group(self, db_session, test_user, monkeypatch):
        from app.config import settings
        monkeypatch.setattr(settings, "FEEDBACK_EDIT_FLAG_REQUIRED", True)
        a = _row(db_session, test_user, kind=FeedbackType.edit, reason=None, editDiff={"owner": {}})
        b = _row(db_session, test_user, kind=FeedbackType.edit, reason=None, editDiff={"owner": {}})
        assert a.groupId is None and b.groupId is None


class TestGroupingApi:
    def test_dashboard_lists_tickets_with_case_count(self, client, db_session, test_user):
        t = _row(db_session, test_user)
        _row(db_session, test_user)
        _row(db_session, test_user)
        rows = client.get("/api/feedback/dashboard", headers=_h(test_user)).json()["rows"]
        mine = [r for r in rows if r["id"] == str(t.id)]
        assert mine and mine[0]["caseCount"] == 3
        assert all(r["groupId"] is None for r in rows)
        raw = client.get("/api/feedback/dashboard", headers=_h(test_user),
                         params={"includeCases": "true"}).json()["rows"]
        assert len([r for r in raw if r["groupId"] == str(t.id)]) == 2

    def test_cases_never_count_against_new_limit(self, client, db_session, test_user):
        old = datetime.now(timezone.utc) - timedelta(days=10)
        t = _row(db_session, test_user, reason="wrong_person", createdAt=old)
        _row(db_session, test_user, reason="wrong_person", createdAt=old)
        stats = client.get("/api/feedback/dashboard/stats", headers=_h(test_user)).json()
        assert stats["newOverLimit"] == 1
        assert t.groupId is None
        raw = client.get("/api/feedback/dashboard", headers=_h(test_user),
                         params={"includeCases": "true"}).json()["rows"]
        states = {r["id"]: r["slaState"] for r in raw}
        assert states[str(t.id)] == "overdue"
        assert [s for r, s in states.items() if r != str(t.id)] == [None]

    def test_list_cases(self, client, db_session, test_user):
        t = _row(db_session, test_user, reasonText="first")
        c = _row(db_session, test_user, reasonText="second")
        cases = client.get(f"/api/feedback/{t.id}/cases", headers=_h(test_user)).json()
        assert [x["id"] for x in cases] == [str(t.id), str(c.id)]
        assert cases[1]["reasonText"] == "second"

    def test_split_and_move(self, client, db_session, test_user):
        t = _row(db_session, test_user)
        c = _row(db_session, test_user)
        other = _row(db_session, test_user, reason="spam")
        r = client.post(f"/api/feedback/{c.id}/move-case", headers=_h(test_user), json={"targetTicketId": None})
        assert r.status_code == 200
        db_session.refresh(c)
        assert c.groupId is None and c.devStatus == "new"
        client.post(f"/api/feedback/{c.id}/move-case", headers=_h(test_user), json={"targetTicketId": str(other.id)})
        db_session.refresh(c)
        assert c.groupId == other.id
        # moving a ticket brings its cases
        client.post(f"/api/feedback/{other.id}/move-case", headers=_h(test_user), json={"targetTicketId": str(t.id)})
        db_session.refresh(c)
        db_session.refresh(other)
        assert other.groupId == t.id and c.groupId == t.id

    def test_move_guards(self, client, db_session, test_user):
        t = _row(db_session, test_user)
        c = _row(db_session, test_user)
        assert client.post(f"/api/feedback/{t.id}/move-case", headers=_h(test_user),
                           json={"targetTicketId": str(t.id)}).status_code == 422
        assert client.post(f"/api/feedback/{t.id}/move-case", headers=_h(test_user),
                           json={"targetTicketId": str(c.id)}).status_code == 422
        assert client.post(f"/api/feedback/{uuid4()}/move-case", headers=_h(test_user),
                           json={"targetTicketId": None}).status_code == 404
