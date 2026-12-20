"""approve-action: failed tools are not 'executed'; rejecting a stale card retires it (#137 items 3, 8)."""
import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.auth import get_auth_token, get_current_user_id
from app.database import get_db
from app.main import app
from app.models import AgentAction, AgentChatSession
from app.routes import chat

USER = str(uuid.uuid4())


class _Query:
    def __init__(self, db, model):
        self.db, self.model = db, model

    def filter(self, *a, **kw):
        return self

    def first(self):
        return self.db.session if self.model is AgentChatSession else self.db.action

    def update(self, values, **kw):
        # Models the conditional UPDATE ... WHERE status = 'pending' (all call sites filter on it,
        # except the final superseded marker, which has no status guard).
        if "userEdits" in values and self.db.action.status != "pending":
            return 0
        for k, v in values.items():
            setattr(self.db.action, k, v)
        return 1


class _FakeDB:
    def __init__(self, status="pending"):
        self.action = SimpleNamespace(
            id=uuid.uuid4(), sessionId=uuid.uuid4(), toolName="draft_email",
            toolArgs={"to": ["a@x.com"], "subject": "Hi", "body": "B"},
            status=status, result=None, userEdits=None, resolvedAt=None,
        )
        self.session = SimpleNamespace(id=self.action.sessionId, userId=USER)

    def query(self, model):
        return _Query(self, model)

    def commit(self):
        pass

    def refresh(self, obj):
        pass


@pytest.fixture()
def api(monkeypatch):
    db = _FakeDB()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_id] = lambda: USER
    app.dependency_overrides[get_auth_token] = lambda: "tok"
    monkeypatch.setattr(chat, "pending_matches", lambda *a, **kw: True)
    # sse-starlette keeps a global asyncio Event; each TestClient request runs its own loop.
    from sse_starlette.sse import AppStatus
    AppStatus.should_exit_event = None
    yield TestClient(app), db
    app.dependency_overrides.clear()


def _resume_yielding(*events):
    async def fake(**kw):
        for e in events:
            yield e
    return fake


def _decide(client, db, decision):
    return client.post("/api/chat/approve-action", json={"action_id": str(db.action.id), "decision": decision})


def test_tool_result_with_error_key_is_failed(api, monkeypatch):
    client, db = api
    err = {"error": "HubSpot is not connected."}
    monkeypatch.setattr(chat, "resume_after_approval", _resume_yielding(
        {"event": "tool_result", "data": {"tool_name": "draft_email", "result": err}}))
    assert _decide(client, db, "approved").status_code == 200
    assert db.action.status == "failed"
    assert db.action.result == err


def test_tool_result_without_error_is_executed(api, monkeypatch):
    client, db = api
    monkeypatch.setattr(chat, "resume_after_approval", _resume_yielding(
        {"event": "tool_result", "data": {"tool_name": "draft_email", "result": {"draftId": "d1"}}}))
    assert _decide(client, db, "approved").status_code == 200
    assert db.action.status == "executed"


def test_stale_rejection_retires_card_without_409(api, monkeypatch):
    client, db = api
    monkeypatch.setattr(chat, "pending_matches", lambda *a, **kw: False)

    def boom(**kw):
        raise AssertionError("graph must not resume for a stale rejection")
    monkeypatch.setattr(chat, "resume_after_approval", boom)

    resp = _decide(client, db, "rejected")
    assert resp.status_code == 200
    assert db.action.status == "rejected"
    assert isinstance(db.action.resolvedAt, datetime)


def test_stale_approval_is_superseded_with_409(api, monkeypatch):
    client, db = api
    monkeypatch.setattr(chat, "pending_matches", lambda *a, **kw: False)
    assert _decide(client, db, "approved").status_code == 409
    assert db.action.status == "superseded"


def test_second_decision_on_resolved_card_is_rejected(api):
    client, db = api
    db.action.status = "rejected"
    assert _decide(client, db, "approved").status_code == 400
