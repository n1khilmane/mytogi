"""Team-only gate on the feedback dashboard (settings.FEEDBACK_TEAM_USER_IDS).

The dashboard shows every user's feedback, so non-team users get 403 on every
dashboard / triage / replay route but keep their own capture routes. Membership is by
user id: an email (any case, any address on a domain) never grants it."""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func

from app.config import settings
from app.models import User
from app.routes.feedback import is_feedback_team


def _headers(user):
    from tests.factories import token_for
    return {"Authorization": f"Bearer {token_for(user)}"}


_ID = "6f1c2a8e-0000-4000-8000-000000000001"


@pytest.mark.parametrize("allow,user_id,expected", [
    ("", _ID, False),
    (_ID, _ID, True),
    (_ID.upper(), _ID, True),
    (f"{uuid4()}, {_ID}", _ID, True),
    (str(uuid4()), _ID, False),
    (_ID, None, False),
])
def test_is_feedback_team(monkeypatch, allow, user_id, expected):
    monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", allow)
    assert is_feedback_team(SimpleNamespace(id=user_id, email="a@togi.ai")) is expected


def test_email_never_grants_team(client, db_session, monkeypatch):
    """Security audit lead 2: registering a team member's address (or a case variant)
    must not open the dashboard."""
    from tests.factories import make_user
    member = make_user(db_session, email=f"lead-{uuid4().hex[:6]}@togi.ai")
    db_session.commit()
    monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", str(member.id))
    r = client.post("/api/auth/register", json={
        "email": member.email.upper(), "password": "pw-1234567890", "name": "x"})
    assert r.status_code == 200  # generic response; the case variant did not become an account
    assert db_session.query(User).filter(func.lower(User.email) == member.email.lower()).count() == 1
    other = f"other-{uuid4().hex[:6]}@togi.ai"
    r = client.post("/api/auth/register", json={"email": other, "password": "pw-1234567890", "name": "x"})
    assert r.status_code == 200
    token = client.post("/api/auth/login", json={"email": other, "password": "pw-1234567890"}).json()["token"]
    assert client.get("/api/feedback/dashboard",
                      headers={"Authorization": f"Bearer {token}"}).status_code == 403


GATED = [
    ("get", "/api/feedback/dashboard"),
    ("get", "/api/feedback/dashboard/stats"),
    ("get", "/api/feedback/dashboard/users"),
    ("get", "/api/feedback/team"),
    ("get", "/api/feedback/replay/models"),
    ("get", f"/api/feedback/{uuid4()}/replays"),
]


class TestTeamGate:
    @pytest.mark.parametrize("method,path", GATED)
    def test_non_team_user_gets_403(self, client, test_user, monkeypatch, method, path):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", str(uuid4()))
        r = getattr(client, method)(path, headers=_headers(test_user))
        assert r.status_code == 403

    def test_non_team_cannot_change_status_or_replay(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", str(uuid4()))
        fid = uuid4()
        assert client.patch(f"/api/feedback/{fid}/status", headers=_headers(test_user),
                            json={"devStatus": "done"}).status_code == 403
        assert client.post(f"/api/feedback/{fid}/replay", headers=_headers(test_user),
                           json={"model": "x"}).status_code == 403
        assert client.post(f"/api/feedback/{fid}/replay-orgchart",
                           headers=_headers(test_user)).status_code == 403

    def test_team_user_reads_dashboard(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", str(test_user.id))
        assert client.get("/api/feedback/dashboard", headers=_headers(test_user)).status_code == 200

    def test_access_endpoint_reports_membership(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", "")
        assert client.get("/api/feedback/access", headers=_headers(test_user)).json() == {"isTeam": False}
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", str(test_user.id))
        assert client.get("/api/feedback/access", headers=_headers(test_user)).json() == {"isTeam": True}

    def test_team_lists_only_allowlisted_users(self, client, db_session, test_user, monkeypatch):
        from tests.factories import make_user
        outsider = make_user(db_session, email=f"x-{uuid4().hex[:6]}@customer.com")
        db_session.commit()
        ids = {m["id"] for m in client.get("/api/feedback/team", headers=_headers(test_user)).json()}
        assert str(test_user.id) in ids
        assert str(outsider.id) not in ids

    def test_capture_routes_stay_open(self, client, test_user, monkeypatch):
        monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", "")
        r = client.get("/api/feedback/candidates/emails", headers=_headers(test_user))
        assert r.status_code == 200
