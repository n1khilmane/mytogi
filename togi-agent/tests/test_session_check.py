"""Agent refuses JWTs whose session is revoked/expired (mirrors backend app/sessions.py)."""
from app import auth
from app.config import settings


class _DB:
    def __init__(self, row):
        self.row, self.calls = row, []

    def execute(self, stmt, params):
        self.calls.append(params)
        return self

    def first(self):
        return self.row


def test_live_session_passes():
    db = _DB((1,))
    assert auth.session_active(db, {"userId": "u", "sid": "s"}) is True
    assert db.calls == [{"sid": "s", "uid": "u"}]


def test_revoked_or_unknown_session_fails():
    assert auth.session_active(_DB(None), {"userId": "u", "sid": "s"}) is False


def test_legacy_token_needs_rollout_flag(monkeypatch):
    assert auth.session_active(_DB((1,)), {"userId": "u"}) is False
    monkeypatch.setattr(settings, "ALLOW_LEGACY_TOKENS", True)
    assert auth.session_active(_DB((1,)), {"userId": "u"}) is True
