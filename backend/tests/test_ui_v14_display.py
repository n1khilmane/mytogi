"""Rollout 06 display enrichment behind ENABLE_UI_V14.

Who-strip people (holder → owner), the linked-Task overlay, subtasks, the
source-thread message count, the project due date, and the Commitment→Task
write-through on PATCH. With the flag off every new field is None and the legacy
shape is unchanged.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings


def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, name) for name in ("client", "db_session", "test_user"))


def _bare_commitment(**overrides):
    """A Commitment instance without a session (unit tests of the pure derivation)."""
    from app.models import Commitment, CommitmentDirection, CommitmentStatus, CommitmentType, OutputClass

    base = dict(
        id=uuid.uuid4(),
        userId=uuid.uuid4(),
        title="Provide data access for sales forecast",
        description="Jordan needs data access",
        status=CommitmentStatus.detected,
        outputClass=OutputClass.user_commitment,
        type=CommitmentType.standard,
        direction=CommitmentDirection.made,
        createdAt=datetime.now(timezone.utc),
    )
    base.update(overrides)
    return Commitment(**base)


class TestPeopleDerivation:
    """Pure: no DB."""

    def test_flag_off_leaves_new_fields_none(self, monkeypatch):
        from app.services.intelligence.commitment_response import to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        r = to_display_response(_bare_commitment())
        assert r.holder is None and r.owner is None and r.owedTo is None
        assert r.area is None and r.projectDueDate is None and r.subtasks is None

    def test_yours_holder_is_me_owner_is_me_by_default(self, monkeypatch):
        from app.services.intelligence.commitment_response import DisplayExtras, to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        r = to_display_response(_bare_commitment(), extras=DisplayExtras(me_email="me@acme.com"))
        assert r.holder.isMe and r.holder.email == "me@acme.com"
        assert r.owner.isMe

    def test_owed_to_is_me_by_default_and_follows_the_user_set_columns(self, monkeypatch):
        from app.models import OutputClass
        from app.services.intelligence.commitment_response import DisplayExtras, to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        r = to_display_response(_bare_commitment(), extras=DisplayExtras(me_email="me@acme.com"))
        assert r.owedTo.isMe and r.owedTo.email == "me@acme.com"
        c = _bare_commitment(
            owedToName="Jenna Ramos", owedToEmail="jenna@acme.com",
            ownership={"project_owner": "Jordan Hale", "user_is_owner": False, "source": "detection"},
        )
        r = to_display_response(c)
        assert r.owedTo.model_dump() == {"name": "Jenna Ramos", "email": "jenna@acme.com", "isMe": False}
        assert r.owner.name == "Jordan Hale"  # owed-to and project owner are independent
        woo = _bare_commitment(outputClass=OutputClass.counterparty_commitment, counterpartyName="Jordan Hale")
        assert to_display_response(woo).owedTo is None

    def test_yours_owner_follows_the_ownership_verdict(self, monkeypatch):
        from app.services.intelligence.commitment_response import to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = _bare_commitment(ownership={"project_owner": "Jordan Hale", "user_is_owner": False, "source": "detection"})
        r = to_display_response(c)
        assert r.holder.isMe
        assert not r.owner.isMe and r.owner.name == "Jordan Hale"

    def test_woo_holder_is_counterparty_owner_is_me(self, monkeypatch):
        from app.models import OutputClass
        from app.services.intelligence.commitment_response import to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = _bare_commitment(
            outputClass=OutputClass.counterparty_commitment,
            counterpartyName="Jordan Hale", counterpartyEmailOrDomain="jordan@lumen.example",
        )
        r = to_display_response(c)
        assert not r.holder.isMe and r.holder.name == "Jordan Hale" and r.holder.email == "jordan@lumen.example"
        assert r.owner.isMe

    def test_area_from_commitment_when_no_task(self, monkeypatch):
        from app.services.intelligence.commitment_response import to_display_response

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        assert to_display_response(_bare_commitment(area="Deals")).area == "Deals"


pytestmark_db = pytest.mark.skipif(
    not _route_fixtures_available(),
    reason="Route tests require DB fixtures (client, db_session, test_user) in tests/conftest.py",
)


@pytestmark_db
class TestDisplayList:
    def _seed(self, db_session, test_user):
        from app.models import TaskStatus
        from tests.factories import make_commitment, make_context, make_email_processed, make_task

        due = datetime(2026, 9, 24, tzinfo=timezone.utc)
        ctx = make_context(db_session, test_user, name="Sales forecast", dueDate=due)
        c = make_commitment(
            db_session, test_user, context=ctx, title="Commitment title",
            sourceThreadId="t-1", sourceId="m-1", acceptedAt=datetime.now(timezone.utc),
        )
        task = make_task(
            db_session, test_user, commitment=c, title="Task title (edited on dashboard)",
            status=TaskStatus.needs_attention, category="Deals", estimatedMinutes=45,
            dueDate=datetime(2026, 9, 5, tzinfo=timezone.utc), agendaOrder=2,
        )
        make_task(db_session, test_user, title="Sub A", status=TaskStatus.needs_attention, parentId=task.id, childPosition=0)
        make_task(db_session, test_user, title="Sub B", status=TaskStatus.completed, parentId=task.id, childPosition=1)
        for i in range(3):
            make_email_processed(db_session, test_user, email_id=f"m-{i}", thread_id="t-1")
        db_session.commit()
        return ctx, c, task

    def test_flag_on_enriches(self, db_session, test_user, monkeypatch):
        from app.services.intelligence.commitment_response import to_display_list

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        ctx, c, task = self._seed(db_session, test_user)
        r = to_display_list(db_session, test_user, [c])[0]
        # Task is the source of truth once it exists.
        assert r.title == "Task title (edited on dashboard)"
        assert r.area == "Deals"
        assert r.estimatedMinutes == 45
        assert r.suggestedDueDate == task.dueDate
        assert r.taskId == task.id
        assert r.projectDueDate == ctx.dueDate
        assert r.subtaskCount == 2
        assert [s.title for s in r.subtasks] == ["Sub A", "Sub B"]
        assert [s.completed for s in r.subtasks] == [False, True]
        assert r.sourceThreadMessageCount == 3
        assert r.holder.isMe and r.holder.email == test_user.email

    def test_flag_off_is_legacy(self, db_session, test_user, monkeypatch):
        from app.services.intelligence.commitment_response import to_display_list

        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        _ctx, c, task = self._seed(db_session, test_user)
        r = to_display_list(db_session, test_user, [c])[0]
        assert r.title == "Commitment title"
        assert r.taskId == task.id  # legacy join still there
        assert r.holder is None and r.subtasks is None and r.sourceThreadMessageCount is None


@pytestmark_db
class TestTaskWriteThrough:
    def test_patch_mirrors_onto_task_when_on(self, client, db_session, test_user, monkeypatch):
        from app.models import TaskStatus
        from tests.factories import auth_headers, make_commitment, make_task

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        c = make_commitment(db_session, test_user, acceptedAt=datetime.now(timezone.utc))
        task = make_task(db_session, test_user, commitment=c, status=TaskStatus.needs_attention)
        db_session.commit()

        resp = client.patch(
            f"/api/commitments/{c.id}", headers=auth_headers(test_user),
            json={"title": "Renamed", "area": "Deals", "estimatedMinutes": 20, "notes": "n", "link": "https://x.y"},
        )
        assert resp.status_code == 200, resp.text
        db_session.refresh(task)
        assert task.title == "Renamed" and task.category == "Deals"
        assert task.estimatedMinutes == 20 and task.notes == "n" and task.link == "https://x.y"
        db_session.refresh(c)
        assert c.area == "Deals"

    def test_patch_leaves_task_alone_when_off(self, client, db_session, test_user, monkeypatch):
        from app.models import TaskStatus
        from tests.factories import auth_headers, make_commitment, make_task

        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        c = make_commitment(db_session, test_user, acceptedAt=datetime.now(timezone.utc))
        task = make_task(db_session, test_user, commitment=c, title="Untouched", status=TaskStatus.needs_attention)
        db_session.commit()
        resp = client.patch(f"/api/commitments/{c.id}", headers=auth_headers(test_user), json={"title": "Renamed"})
        assert resp.status_code == 200
        db_session.refresh(task)
        assert task.title == "Untouched"

    def test_accept_copies_area_to_task(self, client, db_session, test_user):
        from app.models import Task
        from tests.factories import auth_headers, make_commitment

        c = make_commitment(db_session, test_user, area="Support")
        db_session.commit()
        resp = client.post(f"/api/commitments/{c.id}/accept", headers=auth_headers(test_user), json={"status": "needs_attention"})
        assert resp.status_code == 200, resp.text
        task = db_session.query(Task).filter(Task.commitmentId == c.id).first()
        assert task is not None and task.category == "Support"

    @pytest.mark.parametrize("domain,expected", [("Opportunity Conversion", "Opportunity Conversion"), ("Other", None)])
    def test_accept_falls_back_to_the_classified_domain(self, client, db_session, test_user, domain, expected):
        from app.models import Task
        from tests.factories import auth_headers, make_commitment

        c = make_commitment(db_session, test_user, domain=domain)
        db_session.commit()
        resp = client.post(f"/api/commitments/{c.id}/accept", headers=auth_headers(test_user), json={"status": "needs_attention"})
        assert resp.status_code == 200, resp.text
        task = db_session.query(Task).filter(Task.commitmentId == c.id).first()
        assert task is not None and task.category == expected


@pytestmark_db
class TestContextDueDate:
    def test_patch_sets_and_clears(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_context

        ctx = make_context(db_session, test_user)
        db_session.commit()
        when = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
        resp = client.patch(f"/api/contexts/{ctx.id}", headers=auth_headers(test_user), json={"dueDate": when})
        assert resp.status_code == 200, resp.text
        assert resp.json()["dueDate"] is not None
        resp = client.patch(f"/api/contexts/{ctx.id}", headers=auth_headers(test_user), json={"dueDate": None})
        assert resp.status_code == 200
        assert resp.json()["dueDate"] is None
        # Absent ≠ null: a PATCH that does not mention dueDate keeps it.
        client.patch(f"/api/contexts/{ctx.id}", headers=auth_headers(test_user), json={"dueDate": when})
        resp = client.patch(f"/api/contexts/{ctx.id}", headers=auth_headers(test_user), json={"name": "Renamed"})
        assert resp.json()["dueDate"] is not None


class TestInitiativeLabel:
    """Ticket: the panel showed the counterparty's name as the project. One rule, never a person."""

    def _c(self, **kw):
        from types import SimpleNamespace
        return SimpleNamespace(counterpartyName="Tobias Engel", counterpartyEmailOrDomain="tobias@partner.example", **kw)

    def test_precedence_and_person_placeholders(self):
        from types import SimpleNamespace

        from app.services.intelligence.commitment_response import initiative_label

        c = self._c()
        init = SimpleNamespace(name="TTX FF contest")
        ctx = SimpleNamespace(name="Tobias Engel")
        assert initiative_label(c, initiative=init, ownership={"project_label": "FF contest"}, context=ctx) == "TTX FF contest"
        assert initiative_label(c, initiative=SimpleNamespace(name="tobias engel"), ownership={"project_label": "FF contest"}, context=ctx) == "FF contest"
        assert initiative_label(c, initiative=None, ownership={"project_label": "Tobias Engel"}, context=SimpleNamespace(name="Lumen deal")) == "Lumen deal"
        assert initiative_label(c, initiative=None, ownership={}, context=SimpleNamespace(name="tobias@partner.example")) is None
        assert initiative_label(c, initiative=None, ownership=None, context=None) is None
        # An auto-created context is a person placeholder whatever its spelling; a curated one is not.
        auto = SimpleNamespace(name="Dr. T. Engel", autoCreated=True)
        assert initiative_label(c, initiative=SimpleNamespace(name="Dr. T. Engel"), ownership={}, context=auto) is None
        assert initiative_label(c, initiative=None, ownership={}, context=SimpleNamespace(name="Dr. T. Engel", autoCreated=False)) == "Dr. T. Engel"

    def test_display_list_reads_the_initiative(self, db_session, test_user, monkeypatch):
        from app.models import Initiative, OutputClass
        from app.services.intelligence.commitment_response import to_display_list
        from tests.factories import make_commitment, make_context

        monkeypatch.setattr(settings, "ENABLE_UI_V14", True)
        ctx = make_context(db_session, test_user, name="Max Mueller")
        init = Initiative(userId=test_user.id, name="Pilot safety assessment", initiativeType="project", contextId=ctx.id)
        db_session.add(init)
        db_session.flush()
        c = make_commitment(db_session, test_user, context=ctx, output_class=OutputClass.counterparty_commitment,
                            counterpartyName="Max Mueller", initiativeId=init.id)
        bare = make_commitment(db_session, test_user, context=ctx, output_class=OutputClass.counterparty_commitment,
                               counterpartyName="Max Mueller")
        db_session.commit()
        rows = {r.id: r for r in to_display_list(db_session, test_user, [c, bare])}
        assert rows[c.id].initiativeName == "Pilot safety assessment" and rows[c.id].initiativeId == init.id
        assert rows[bare.id].initiativeName is None  # the context is a person placeholder
        assert rows[bare.id].contextName == "Max Mueller"  # raw field still there for the picker
        monkeypatch.setattr(settings, "ENABLE_UI_V14", False)
        off = to_display_list(db_session, test_user, [c])[0]
        assert off.initiativeName is None and off.initiativeId is None
