"""Rollout 04 phase 1: counterparty dashboard N+1 removal + batched task reorder.

Unit tests drive `_DashboardPrefetch` with a MagicMock session; the DB-backed
tests (skip without the test Postgres) count real statements.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest


def _ctx(account_id=None):
    return SimpleNamespace(id=uuid4(), accountId=account_id, userId=uuid4())


class TestDashboardPrefetchUnit:
    def _db(self, *, accounts=(), drafts=(), prefs=()):
        """MagicMock session whose query(...) returns canned rows by model."""
        from app.models import Account, CounterpartyFollowupPreference, FollowupDraft

        db = MagicMock()
        canned = {Account: list(accounts), FollowupDraft: list(drafts),
                  CounterpartyFollowupPreference: list(prefs)}

        def query(model):
            q = MagicMock()
            q.filter.return_value = q
            q.outerjoin.return_value = q  # active_drafts_query joins the lead commitment
            q.order_by.return_value = q
            q.all.return_value = canned[model]
            return q

        db.query.side_effect = query
        return db

    def test_three_queries_regardless_of_card_count(self):
        from app.routes.counterparty_dashboard import _DashboardPrefetch

        acc = SimpleNamespace(id=uuid4(), name="Acme")
        contexts = [_ctx(acc.id) for _ in range(25)]
        db = self._db(accounts=[acc])

        pf = _DashboardPrefetch(db, user_id=uuid4(), contexts=contexts)

        assert db.query.call_count == 3
        assert all(pf.account_name(c) == "Acme" for c in contexts)

    def test_no_account_query_when_no_context_has_account(self):
        from app.models import Account
        from app.routes.counterparty_dashboard import _DashboardPrefetch

        db = self._db()
        pf = _DashboardPrefetch(db, user_id=uuid4(), contexts=[_ctx(), _ctx()])

        assert Account not in [c.args[0] for c in db.query.call_args_list]
        assert pf.account_name(_ctx()) is None

    def test_latest_active_draft_per_context_counterparty(self):
        from app.routes.counterparty_dashboard import _DashboardPrefetch

        ctx = _ctx()
        newer = SimpleNamespace(contextId=ctx.id, counterpartyEmailOrDomain="jane@acme.com", generatedAt=2)
        older = SimpleNamespace(contextId=ctx.id, counterpartyEmailOrDomain="jane@acme.com", generatedAt=1)
        other = SimpleNamespace(contextId=ctx.id, counterpartyEmailOrDomain="bob@acme.com", generatedAt=3)
        # Query returns newest-first (order_by desc generatedAt).
        db = self._db(drafts=[other, newer, older])

        pf = _DashboardPrefetch(db, user_id=uuid4(), contexts=[ctx])

        assert pf.active_draft(ctx, "jane@acme.com") is newer
        assert pf.active_draft(ctx, "bob@acme.com") is other
        assert pf.active_draft(ctx, "nobody@acme.com") is None

    def test_auto_draft_preference_resolution_matches_service(self):
        from app.models import FollowupAutoDraft
        from app.routes.counterparty_dashboard import _DashboardPrefetch
        from app.services.followup.trigger import GLOBAL_DEFAULT_KEY

        prefs = [
            SimpleNamespace(counterpartyEmailOrDomain="jane@acme.com", autoDraft=FollowupAutoDraft.no.value),
            SimpleNamespace(counterpartyEmailOrDomain=GLOBAL_DEFAULT_KEY, autoDraft=FollowupAutoDraft.surface_only.value),
        ]
        db = self._db(prefs=prefs)
        pf = _DashboardPrefetch(db, user_id=uuid4(), contexts=[_ctx()])

        assert pf.auto_draft_preference("jane@acme.com") == FollowupAutoDraft.no
        # Unknown counterparty → global default row.
        assert pf.auto_draft_preference("bob@acme.com") == FollowupAutoDraft.surface_only

    def test_auto_draft_preference_defaults_to_yes(self):
        from app.models import FollowupAutoDraft
        from app.routes.counterparty_dashboard import _DashboardPrefetch

        pf = _DashboardPrefetch(self._db(), user_id=uuid4(), contexts=[_ctx()])
        assert pf.auto_draft_preference("anyone@x.com") == FollowupAutoDraft.yes
        assert pf.auto_draft_preference(None) == FollowupAutoDraft.yes


# ---------------------------------------------------------------------------
# DB-backed: statement counts through the real routes.
# ---------------------------------------------------------------------------

def _route_fixtures_available() -> bool:
    try:
        from tests import conftest  # type: ignore[import-not-found]
    except Exception:
        return False
    return all(hasattr(conftest, n) for n in ("client", "db_session", "test_user"))


class _StatementCounter:
    def __init__(self, engine):
        from sqlalchemy import event
        self.engine = engine
        self.event = event
        self.statements = []

    def _on_cursor(self, conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith(("SELECT", "UPDATE", "INSERT", "DELETE")):
            self.statements.append(statement)

    def __enter__(self):
        self.event.listen(self.engine, "before_cursor_execute", self._on_cursor)
        return self

    def __exit__(self, *exc):
        self.event.remove(self.engine, "before_cursor_execute", self._on_cursor)


@pytest.mark.skipif(not _route_fixtures_available(), reason="needs DB fixtures")
class TestDashboardQueryCountDB:
    def test_query_count_flat_in_card_count(self, client, db_session, test_user):
        from app.models import CommitmentStatus, OutputClass, RelevanceTier
        from tests.factories import auth_headers, make_commitment, make_context

        def seed(n):
            for i in range(n):
                ctx = make_context(db_session, test_user, name=f"Ctx {i}")
                make_commitment(
                    db_session, test_user, context=ctx,
                    title=f"Waiting {i}", description=f"Waiting on {i}",
                    output_class=OutputClass.counterparty_commitment,
                    status=CommitmentStatus.detected,
                    relevanceTier=RelevanceTier.high.value,
                    counterpartyName=f"P{i}", counterpartyEmailOrDomain=f"p{i}@acme.com",
                )
            db_session.commit()

        engine = db_session.get_bind()
        seed(2)
        with _StatementCounter(engine) as c2:
            assert client.get("/api/counterparty-dashboard", headers=auth_headers(test_user)).status_code == 200
        seed(8)
        with _StatementCounter(engine) as c10:
            assert client.get("/api/counterparty-dashboard", headers=auth_headers(test_user)).status_code == 200

        # Prefetch lookups are constant; only per-card timeline work may scale.
        # Before this change the delta was >= 3 per extra card (24 for 8 cards).
        assert len(c10.statements) - len(c2.statements) < 3 * 8


@pytest.mark.skipif(not _route_fixtures_available(), reason="needs DB fixtures")
class TestReorderBatchedDB:
    def test_reorder_uses_one_select(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_task

        tasks = [make_task(db_session, test_user, title=f"T{i}") for i in range(6)]
        db_session.commit()
        ids = [str(t.id) for t in reversed(tasks)]

        with _StatementCounter(db_session.get_bind()) as c:
            resp = client.post("/api/tasks/reorder", headers=auth_headers(test_user), json={"taskIds": ids})
        assert resp.status_code == 200
        selects = [s for s in c.statements if s.lstrip().upper().startswith("SELECT") and "tasks" in s]
        assert len(selects) == 1
        for t in tasks:
            db_session.refresh(t)
        assert [t.position for t in reversed(tasks)] == list(range(6))

    def test_reorder_agenda_single_update(self, client, db_session, test_user):
        from tests.factories import auth_headers, make_task

        tasks = [make_task(db_session, test_user, title=f"A{i}") for i in range(5)]
        db_session.commit()
        ids = [str(t.id) for t in reversed(tasks)]

        with _StatementCounter(db_session.get_bind()) as c:
            resp = client.post("/api/tasks/reorder-agenda", headers=auth_headers(test_user), json={"orderedTaskIds": ids})
        assert resp.status_code == 200
        updates = [s for s in c.statements if s.lstrip().upper().startswith("UPDATE")]
        assert len(updates) == 1
        for t in tasks:
            db_session.refresh(t)
        assert [t.agendaOrder for t in reversed(tasks)] == [1, 2, 3, 4, 5]

    def test_reorder_agenda_duplicate_id_last_occurrence_wins(self, client, db_session, test_user):
        """Same semantics as the old per-id UPDATE loop."""
        from tests.factories import auth_headers, make_task

        a = make_task(db_session, test_user, title="A")
        b = make_task(db_session, test_user, title="B")
        db_session.commit()

        resp = client.post("/api/tasks/reorder-agenda", headers=auth_headers(test_user),
                           json={"orderedTaskIds": [str(a.id), str(b.id), str(a.id)]})
        assert resp.status_code == 200
        db_session.refresh(a)
        db_session.refresh(b)
        assert a.agendaOrder == 3
        assert b.agendaOrder == 2
