"""Rollout 06: PATCH /api/commitments/{id}/people (hand off / back to me / owner),
GET /{id}/display, and the Activity lines those actions produce.
"""
from datetime import datetime, timezone

import pytest

from app.config import settings


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


pytestmark = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)

JORDAN = {"name": "Jordan Hale", "email": "jordan@lumen.example"}


def _accepted_yours(db_session, test_user, **overrides):
    from app.models import TaskStatus
    from tests.factories import make_commitment, make_task

    c = make_commitment(
        db_session, test_user, title="Provide data access",
        acceptedAt=datetime.now(timezone.utc), sourceThreadId="t-1", sourceId="m-1", **overrides,
    )
    task = make_task(db_session, test_user, commitment=c, title="Provide data access",
                     status=TaskStatus.needs_attention, agendaOrder=3)
    db_session.commit()
    return c, task


class TestGate:
    def test_404_while_flag_off(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        c, _ = _accepted_yours(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"holder": JORDAN})
        assert resp.status_code == 404
        assert client.get(f"/api/commitments/{c.id}/display", headers=auth_headers(test_user)).status_code == 404


class TestHandOffAndBack:
    def test_hand_off_flips_row_and_task(self, client, db_session, test_user, monkeypatch):
        from app.models import (
            CommitmentEventLog,
            CommitmentEventType,
            FeedbackType,
            OutputClass,
            SuggestionFeedback,
            TaskStatus,
        )
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c, task = _accepted_yours(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"holder": JORDAN})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["hidden"] is False
        assert body["commitment"]["outputClass"] == "counterparty_commitment"
        assert body["commitment"]["holder"] == {"name": "Jordan Hale", "email": "jordan@lumen.example", "isMe": False}
        assert body["commitment"]["owner"]["isMe"] is True
        assert body["task"]["status"] == "pending"

        db_session.refresh(c)
        db_session.refresh(task)
        assert c.outputClass == OutputClass.counterparty_commitment
        assert c.counterpartyName == "Jordan Hale" and c.counterpartyEmailOrDomain == "jordan@lumen.example"
        assert c.counterpartyKind.value == "external"
        assert task.status == TaskStatus.pending and task.agendaOrder is None
        assert task.flags["blocker"]["personName"] == "Jordan Hale"
        assert task.flags["awaitingParty"] == "external"

        ev = db_session.query(CommitmentEventLog).filter(
            CommitmentEventLog.commitmentId == c.id,
            CommitmentEventLog.eventType == CommitmentEventType.human_action,
        ).order_by(CommitmentEventLog.createdAt.desc()).first()
        assert ev.payload["action"] == "hand_off" and ev.payload["to"] == "Jordan Hale"
        fb = db_session.query(SuggestionFeedback).filter(
            SuggestionFeedback.commitmentId == c.id, SuggestionFeedback.feedbackType == FeedbackType.edit,
        ).one()
        assert fb.editDiff["holder"] == {"before": "you", "after": "Jordan Hale"}
        # The feedback describes the row BEFORE the flip: it was the user's commitment.
        assert fb.pipeline == "commitment_v1"
        assert fb.originalSuggestion["outputClass"] == "user_commitment"

        # The hand-off shows up in the Awaiting timeline with the actor.
        detail = client.get(f"/api/tasks/{task.id}/awaiting-detail", headers=auth_headers(test_user))
        assert detail.status_code == 200
        lines = [(h["text"], h["actor"]) for h in detail.json()["history"]]
        assert ("Handed off to Jordan Hale", "you") in lines
        assert not any(t == "Commitment detected" for t, _ in lines)

    def test_back_to_me_restores(self, client, db_session, test_user, monkeypatch):
        from app.models import OutputClass, TaskStatus
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c, task = _accepted_yours(db_session, test_user)
        h = auth_headers(test_user)
        assert client.patch(f"/api/commitments/{c.id}/people", headers=h, json={"holder": JORDAN}).status_code == 200
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=h, json={"holder": {"email": test_user.email}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["commitment"]["outputClass"] == "user_commitment"
        db_session.refresh(c)
        db_session.refresh(task)
        assert c.outputClass == OutputClass.user_commitment
        assert task.status == TaskStatus.needs_attention and task.agendaOrder is None
        assert "blocker" not in (task.flags or {}) and "pendingSince" not in (task.flags or {})

    def test_detected_hand_off_stays_visible_in_sidebar(self, client, db_session, test_user, monkeypatch):
        """A detected card re-homed before accept bypasses the thread_has_completed gate."""
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        monkeypatch.setattr(settings, "ENABLE_COMPOSITION_V22", True)
        c = make_commitment(db_session, test_user, sourceThreadId="t-9", sourceId="m-9")
        db_session.commit()
        h = auth_headers(test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=h, json={"holder": JORDAN})
        assert resp.status_code == 200, resp.text
        assert resp.json()["task"] is None
        db_session.refresh(c)
        assert "user_reclassified" in (c.flags or [])
        listed = client.get("/api/gmail/contextual-commitments?messageId=m-9&threadId=t-9&includeCounterparty=true", headers=h)
        assert listed.status_code == 200
        assert [r["id"] for r in listed.json()] == [str(c.id)]
        assert listed.json()[0]["outputClass"] == "counterparty_commitment"

    def test_holder_change_on_woo(self, client, db_session, test_user, monkeypatch):
        from app.models import OutputClass
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            counterpartyName="Jordan Hale", counterpartyEmailOrDomain="jordan@lumen.example",
        )
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": {"name": "Maya Patel", "email": "maya@lumen.example"}})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.outputClass == OutputClass.counterparty_commitment and c.counterpartyName == "Maya Patel"


class TestOwedTo:
    """UI v4: "Owed to" on your own commitments is its own field, never the Gate C owner."""

    def test_set_and_clear_owed_to(self, client, db_session, test_user, monkeypatch):
        from app.models import CommitmentEventLog, CommitmentEventType
        from tests.factories import auth_headers, make_context

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        ctx = make_context(db_session, test_user)
        c, _ = _accepted_yours(db_session, test_user, context=ctx, counterpartyEmailOrDomain="jordan@lumen.example")
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"owedTo": JORDAN})
        assert resp.status_code == 200, resp.text
        body = resp.json()["commitment"]
        assert body["owedTo"] == {"name": "Jordan Hale", "email": "jordan@lumen.example", "isMe": False}
        assert body["owner"]["isMe"] is True  # project owner untouched
        db_session.refresh(c)
        db_session.refresh(ctx)
        assert (c.owedToName, c.owedToEmail) == ("Jordan Hale", "jordan@lumen.example")
        assert c.ownership is None  # no Gate C verdict written
        assert not (ctx.responsibilityAssessment or {}).get("ownership")  # no sticky slot
        ev = db_session.query(CommitmentEventLog).filter(
            CommitmentEventLog.commitmentId == c.id,
            CommitmentEventLog.eventType == CommitmentEventType.human_action,
        ).order_by(CommitmentEventLog.createdAt.desc()).first()
        assert ev.payload["action"] == "owed_to_changed" and ev.payload["to"] == "Jordan Hale"

        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"owedTo": {"email": test_user.email}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["commitment"]["owedTo"]["isMe"] is True
        db_session.refresh(c)
        assert c.owedToName is None and c.owedToEmail is None

    def test_owed_to_on_a_waiting_on_is_refused(self, client, db_session, test_user, monkeypatch):
        from app.models import OutputClass
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(db_session, test_user, output_class=OutputClass.counterparty_commitment,
                            counterpartyName="Jordan Hale", counterpartyEmailOrDomain="jordan@lumen.example")
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"owedTo": JORDAN})
        assert resp.status_code == 400


class TestOwnerAndHidden:
    def test_owner_change_writes_ownership(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers, make_context

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        ctx = make_context(db_session, test_user)
        c, _ = _accepted_yours(db_session, test_user, context=ctx, counterpartyEmailOrDomain="jordan@lumen.example")
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"owner": JORDAN})
        assert resp.status_code == 200, resp.text
        body = resp.json()["commitment"]
        assert body["owner"] == {"name": "Jordan Hale", "email": None, "isMe": False}
        assert body["holder"]["isMe"] is True
        db_session.refresh(c)
        assert c.ownership["user_is_owner"] is False and c.ownership["project_owner"] == "Jordan Hale"
        assert c.ownership["source"] == "user"

    def test_accepted_neither_me_is_refused(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c, _ = _accepted_yours(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": JORDAN, "owner": JORDAN})
        assert resp.status_code == 400

    def test_detected_neither_me_is_hidden(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(db_session, test_user)
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": JORDAN, "owner": JORDAN})
        assert resp.status_code == 200, resp.text
        assert resp.json()["hidden"] is True
        db_session.refresh(c)
        assert c.suppressedByGate == "ownership"

    def test_completed_is_read_only(self, client, db_session, test_user, monkeypatch):
        from app.models import CommitmentStatus
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(db_session, test_user, status=CommitmentStatus.completed, completedAt=datetime.now(timezone.utc))
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"holder": JORDAN})
        assert resp.status_code == 400

    def test_display_endpoint(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c, task = _accepted_yours(db_session, test_user)
        resp = client.get(f"/api/commitments/{c.id}/display", headers=auth_headers(test_user))
        assert resp.status_code == 200
        body = resp.json()
        assert body["taskId"] == str(task.id) and body["holder"]["isMe"] is True and body["agendaOrder"] == 1


class TestReviewFollowUps:
    """#47 review: feedback snapshot, un-hide, explicit-null PATCH, context ownership."""

    def test_unhidden_when_user_is_holder_again(self, client, db_session, test_user, monkeypatch):
        from app.models import CommitmentDirection, OutputClass
        from tests.factories import auth_headers, make_commitment

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(
            db_session, test_user, sourceThreadId="t-5", sourceId="m-5",
            output_class=OutputClass.counterparty_commitment, direction=CommitmentDirection.received,
            counterpartyName="Jordan Hale", counterpartyEmailOrDomain="jordan@lumen.example",
            ownership={"project_owner": "Someone Else", "user_is_owner": False},
            suppressedByGate="ownership",
        )
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": {"email": test_user.email}})
        assert resp.status_code == 200, resp.text
        assert resp.json()["hidden"] is False
        db_session.refresh(c)
        assert c.suppressedByGate is None

    def test_patch_explicit_null_clears_and_omitted_keeps(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment, make_context

        ctx = make_context(db_session, test_user)
        c = make_commitment(db_session, test_user, context=ctx, estimatedMinutes=30,
                            deadlines={"explicit_deadline": "2026-10-20"}, sourceThreadId="t-6", sourceId="m-6")
        db_session.commit()
        h = auth_headers(test_user)
        resp = client.patch(f"/api/commitments/{c.id}", headers=h,
                            json={"dueDate": None, "estimatedMinutes": None, "primaryContextId": None})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.estimatedMinutes is None and c.primaryContextId is None
        assert "explicit_deadline" not in (c.deadlines or {})

        c2 = make_commitment(db_session, test_user, context=ctx, estimatedMinutes=30, sourceThreadId="t-7", sourceId="m-7")
        db_session.commit()
        assert client.patch(f"/api/commitments/{c2.id}", headers=h, json={"title": "Renamed"}).status_code == 200
        db_session.refresh(c2)
        assert c2.estimatedMinutes == 30 and c2.primaryContextId == ctx.id

    def test_patch_rejects_another_users_context(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_commitment, make_context, make_user

        other = make_user(db_session)
        foreign = make_context(db_session, other)
        c = make_commitment(db_session, test_user, sourceThreadId="t-8", sourceId="m-8")
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}", headers=auth_headers(test_user),
                            json={"primaryContextId": str(foreign.id)})
        assert resp.status_code == 404
        db_session.refresh(c)
        assert c.primaryContextId is None


class TestHolders:
    """UI v4: several people on one waiting-on item — holders[0] is the primary, the rest extraHolders."""

    def _woo(self, db_session, test_user):
        from app.models import OutputClass
        from tests.factories import make_commitment

        c = make_commitment(
            db_session, test_user, output_class=OutputClass.counterparty_commitment,
            counterpartyName="Tara Gopal", counterpartyEmailOrDomain="tara@partner.example",
        )
        db_session.commit()
        return c

    def test_set_several_holders(self, client, db_session, test_user, monkeypatch):
        from app.models import CommitmentEventLog, OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        holders = [
            {"name": "Steffen Bauer", "email": "steffen@partner.example"},
            {"name": "Paul Brenner", "email": "paul@partner.example"},
            {"name": "Paul Brenner", "email": "PAUL@partner.example"},   # dupe (case)
            {"name": "Steffen Bauer", "email": "steffen@partner.example"},  # equals the primary
            {"name": "Lena Graf", "email": None},
        ]
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"holders": holders})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.outputClass == OutputClass.counterparty_commitment
        assert (c.counterpartyName, c.counterpartyEmailOrDomain) == ("Steffen Bauer", "steffen@partner.example")
        assert c.extraHolders == [
            {"name": "Paul Brenner", "email": "paul@partner.example"},
            {"name": "Lena Graf", "email": None},
        ]
        names = [h["name"] for h in resp.json()["commitment"]["holders"]]
        assert names == ["Steffen Bauer", "Paul Brenner", "Lena Graf"]
        actions = [e.payload["action"] for e in db_session.query(CommitmentEventLog).filter(CommitmentEventLog.commitmentId == c.id)]
        assert "holder_changed" in actions and "holders_changed" in actions

    def test_take_back_clears_extra_holders(self, client, db_session, test_user, monkeypatch):
        from app.models import OutputClass
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        c.extraHolders = [{"name": "Paul Brenner", "email": "paul@partner.example"}]
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holders": [{"name": test_user.name, "email": test_user.email}]})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.outputClass == OutputClass.user_commitment and c.extraHolders is None
        assert resp.json()["commitment"]["holders"] == []

    def test_holder_only_drops_the_new_primary_from_the_extras(self, client, db_session, test_user, monkeypatch):
        """The old `{holder}` path (extension sidebar, panel) must not leave the new primary as an extra."""
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        c.extraHolders = [{"name": "Paul Brenner", "email": "paul@partner.example"}, {"name": "Lena Graf", "email": None}]
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": {"name": "Paul Brenner", "email": "PAUL@partner.example"}})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.counterpartyEmailOrDomain == "PAUL@partner.example"
        assert c.extraHolders == [{"name": "Lena Graf", "email": None}]
        assert [h["name"] for h in resp.json()["commitment"]["holders"]] == ["Paul Brenner", "Lena Graf"]

    def test_unchanged_primary_is_a_no_op(self, client, db_session, test_user, monkeypatch):
        """Adding an extra resends the primary: same key → no rewrite, no holder_changed event."""
        from app.models import CommitmentEventLog
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holders": [{"name": "Them", "email": "TARA@partner.example"},
                                              {"name": "Paul Brenner", "email": "paul@partner.example"}]})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert (c.counterpartyName, c.counterpartyEmailOrDomain) == ("Tara Gopal", "tara@partner.example")
        assert c.extraHolders == [{"name": "Paul Brenner", "email": "paul@partner.example"}]
        actions = [e.payload["action"] for e in db_session.query(CommitmentEventLog).filter(CommitmentEventLog.commitmentId == c.id)]
        assert actions == ["holders_changed"]

    def test_user_is_never_an_extra_holder(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holders": [{"name": "Tara Gopal", "email": "tara@partner.example"},
                                              {"name": test_user.name, "email": test_user.email}]})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.extraHolders is None

    def test_holders_validation(self, client, db_session, test_user, monkeypatch):
        """Bounded list; one plain address each (these become the draft's Cc header)."""
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        url, h = f"/api/commitments/{c.id}/people", auth_headers(test_user)
        many = [{"name": f"P{i}", "email": f"p{i}@partner.example"} for i in range(21)]
        assert client.patch(url, headers=h, json={"holders": many}).status_code == 422
        for bad in ("a@x.example,b@y.example", "a@x.example; b@y.example", "paul@x.example\r\nBcc: z@y.example"):
            assert client.patch(url, headers=h, json={"holders": [{"name": "Paul", "email": bad}]}).status_code == 422, bad
        # A display-name form (the panel resends the stored primary as-is) is reduced to its address.
        ok = client.patch(url, headers=h, json={"holders": [{"name": "Them", "email": "tara@partner.example"},
                                                            {"name": "Paul", "email": '"Paul" <paul@x.example>'},
                                                            {"name": "Domain only", "email": "partner.example"}]})
        assert ok.status_code == 200, ok.text
        db_session.refresh(c)
        assert c.extraHolders == [{"name": "Paul", "email": "paul@x.example"}, {"name": "Domain only", "email": "partner.example"}]

    def test_rename_primary_keeps_address(self, client, db_session, test_user, monkeypatch):
        """Same address, new name ("Them" → the real name) is a change, not a resend."""
        from app.models import CommitmentEventLog
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holder": {"name": "Tara G.", "email": "tara@partner.example"}})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert (c.counterpartyName, c.counterpartyEmailOrDomain) == ("Tara G.", "tara@partner.example")
        actions = [e.payload["action"] for e in db_session.query(CommitmentEventLog).filter(CommitmentEventLog.commitmentId == c.id)]
        assert actions == ["holder_changed"]

    def test_name_only_extra_sharing_the_users_first_name_is_kept(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        first = (test_user.name or "Test User").split()[0]
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user),
                            json={"holders": [{"name": "Tara Gopal", "email": "tara@partner.example"},
                                              {"name": first, "email": None}]})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.extraHolders == [{"name": first, "email": None}]

    def test_empty_holders_is_400(self, client, db_session, test_user, monkeypatch):
        from tests.factories import auth_headers

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = self._woo(db_session, test_user)
        resp = client.patch(f"/api/commitments/{c.id}/people", headers=auth_headers(test_user), json={"holders": []})
        assert resp.status_code == 400
