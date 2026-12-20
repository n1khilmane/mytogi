"""Agent DB reads must be scoped to the requesting user (security audit: unscoped-db-reads)."""
import asyncio

from app.services import togi_client


class _Result:
    def fetchone(self):
        return None

    def fetchall(self):
        return []


class _FakeDB:
    def __init__(self):
        self.calls = []

    def execute(self, stmt, params):
        self.calls.append((str(stmt), params))
        return _Result()


def _assert_scoped(db, user_id):
    assert db.calls, "expected a DB query"
    for sql, params in db.calls:
        assert '"userId" = :user_id' in sql, sql
        assert params["user_id"] == user_id


def test_get_deal_context_scoped_to_user():
    db = _FakeDB()
    asyncio.run(togi_client.get_deal_context("user-a", "deal_victim_at_example_com", db=db))
    _assert_scoped(db, "user-a")


def test_search_contacts_scoped_to_user():
    db = _FakeDB()
    asyncio.run(togi_client.search_contacts("user-a", "%", db=db))
    _assert_scoped(db, "user-a")


def test_get_thread_summary_scoped_to_user():
    db = _FakeDB()
    asyncio.run(togi_client.get_thread_summary("user-a", "thread-b", db=db))
    _assert_scoped(db, "user-a")


def test_get_tasks_thread_enrichment_scoped_to_user(monkeypatch):
    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"source": "email", "sourceRef": "Re: Hello", "title": "t"}]

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, path):
            return _Resp()

    async def _fake_client(token):
        return _Client()

    monkeypatch.setattr(togi_client, "_get_client", _fake_client)
    db = _FakeDB()
    asyncio.run(togi_client.get_tasks("tok", "user-a", db=db))
    _assert_scoped(db, "user-a")
