"""SEC-15 (weak JWT secret refused in production), SEC-16 (Socket.IO re-validates the
session), SEC-18 (refresh-token reuse detection)."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
import structlog
from pydantic import ValidationError

from app import realtime
from app.auth import hash_password
from app.config import Settings, settings
from app.models import AuthSession, RetiredRefreshToken, User
from app.sessions import create_session

# --- SEC-15 --------------------------------------------------------------------------------

_BASE = dict(DATABASE_URL="postgresql://x", GOOGLE_CLIENT_ID="a", GOOGLE_CLIENT_SECRET="b",
             GOOGLE_REDIRECT_URI="http://x")


def _settings(secret, environment="production"):
    return Settings(_env_file=None, JWT_SECRET=secret, ENVIRONMENT=environment,
                    TOKEN_ENCRYPTION_KEY=settings.TOKEN_ENCRYPTION_KEY, **_BASE)


@pytest.mark.parametrize("secret", [
    "short",
    "a" * 31,
    "GENERATE_SECURE_SECRET_HERE",
    "your-super-secret-jwt-key-change-in-production",
    "dev_secret_change_in_production_12345678",
    "changeme" * 5,
    " " * 40,
])
def test_production_refuses_weak_or_placeholder_jwt_secret(secret):
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        _settings(secret)


def test_production_accepts_a_generated_secret():
    assert _settings("9f2c" * 16).JWT_SECRET == "9f2c" * 16


@pytest.mark.parametrize("environment", ["development", "test"])
def test_other_environments_keep_short_secrets(environment):
    assert _settings("short", environment).JWT_SECRET == "short"


# --- SEC-18 --------------------------------------------------------------------------------

def _user(db):
    u = User(email="reuse@example.com", name="R", passwordHash=hash_password("correct-horse-battery"))
    db.add(u)
    db.commit()
    return u


def _age_rotation(db, minutes=5):
    db.query(AuthSession).update({"rotatedAt": datetime.now(timezone.utc) - timedelta(minutes=minutes)})
    db.commit()


def _refresh(client, token):
    return client.post("/api/auth/refresh", json={"refreshToken": token})


def test_replay_after_grace_revokes_the_session(client, db_session):
    user = _user(db_session)
    access, first = create_session(db_session, user, "extension")
    second = _refresh(client, first).json()["refreshToken"]
    third = _refresh(client, second).json()["refreshToken"]
    _age_rotation(db_session)

    with structlog.testing.capture_logs() as logs:
        assert _refresh(client, first).status_code == 401  # replay of an old token
    assert any(entry["event"] == "refresh_token_reuse_detected" for entry in logs)
    assert db_session.query(AuthSession).one().revokedAt is not None
    # The legitimate holder of the newest token is out too, and so is the access token.
    assert _refresh(client, third).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401


def test_replay_of_an_older_generation_is_detected_not_only_the_previous_one(client, db_session):
    user = _user(db_session)
    _, t0 = create_session(db_session, user, "extension")
    t1 = _refresh(client, t0).json()["refreshToken"]
    t2 = _refresh(client, t1).json()["refreshToken"]
    _refresh(client, t2)
    _age_rotation(db_session)
    assert _refresh(client, t0).status_code == 401  # two rotations back: no longer prev, still known
    assert db_session.query(AuthSession).one().revokedAt is not None


def test_multi_tab_grace_does_not_trigger_reuse_detection(client, db_session):
    """bc6a860: two tabs presenting the same cookie within 30s both succeed, nothing is revoked."""
    _user(db_session)
    client.post("/api/auth/login", json={"email": "reuse@example.com", "password": "correct-horse-battery"})
    old_cookie = client.cookies.get("togi_refresh")
    assert client.post("/api/auth/refresh").status_code == 200
    client.cookies.set("togi_refresh", old_cookie, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 200  # second tab, same old cookie
    assert db_session.query(AuthSession).one().revokedAt is None
    # and the session still renews with the cookie the first tab was given
    assert db_session.query(RetiredRefreshToken).count() == 1


def test_extension_grace_retry_still_works_and_is_not_a_replay(client, db_session):
    user = _user(db_session)
    _, t0 = create_session(db_session, user, "extension")
    _refresh(client, t0)
    retry = _refresh(client, t0)  # lost response, retried inside the grace window
    assert retry.status_code == 200
    assert db_session.query(AuthSession).one().revokedAt is None
    assert _refresh(client, retry.json()["refreshToken"]).status_code == 200


def test_unknown_token_revokes_nothing(client, db_session):
    user = _user(db_session)
    create_session(db_session, user, "extension")
    assert _refresh(client, "never-issued").status_code == 401
    assert db_session.query(AuthSession).one().revokedAt is None


def test_replay_only_revokes_its_own_session(client, db_session):
    user = _user(db_session)
    _, a0 = create_session(db_session, user, "extension")
    _, b0 = create_session(db_session, user, "web")
    _refresh(client, a0)
    _age_rotation(db_session)
    assert _refresh(client, a0).status_code == 401
    live = db_session.query(AuthSession).filter(AuthSession.revokedAt.is_(None)).all()
    assert [s.client for s in live] == ["web"]
    assert _refresh(client, b0).status_code == 200


def test_retired_tokens_are_stored_hashed_and_follow_the_session(client, db_session):
    user = _user(db_session)
    _, t0 = create_session(db_session, user, "extension")
    _refresh(client, t0)
    row = db_session.query(RetiredRefreshToken).one()
    assert t0 not in row.tokenHash and len(row.tokenHash) == 64
    db_session.query(AuthSession).delete()
    db_session.commit()
    assert db_session.query(RetiredRefreshToken).count() == 0  # cascade


# --- SEC-16 --------------------------------------------------------------------------------

def test_socket_is_disconnected_once_its_session_is_revoked(monkeypatch):
    monkeypatch.setattr(settings, "SOCKETIO_REVALIDATE_SECONDS", 0.01)
    states = iter([True, True, False])
    checked, disconnected = [], []
    monkeypatch.setattr(realtime, "_session_still_active", lambda u, s: checked.append((u, s)) or next(states))

    async def fake_disconnect(sid):
        disconnected.append(sid)

    monkeypatch.setattr(realtime.sio, "disconnect", fake_disconnect)
    asyncio.run(asyncio.wait_for(realtime._revalidate_loop("sock1", "user1", "sess1"), timeout=5))
    assert disconnected == ["sock1"]
    assert checked == [("user1", "sess1")] * 3


def test_revalidation_survives_a_database_error(monkeypatch):
    monkeypatch.setattr(settings, "SOCKETIO_REVALIDATE_SECONDS", 0.01)
    results = iter([RuntimeError("db down"), False])

    def flaky(u, s):
        r = next(results)
        if isinstance(r, Exception):
            raise r
        return r

    disconnected = []

    async def fake_disconnect(sid):
        disconnected.append(sid)

    monkeypatch.setattr(realtime, "_session_still_active", flaky)
    monkeypatch.setattr(realtime.sio, "disconnect", fake_disconnect)
    asyncio.run(asyncio.wait_for(realtime._revalidate_loop("sock1", "user1", "sess1"), timeout=5))
    assert disconnected == ["sock1"]


def test_only_session_bound_connections_are_watched(monkeypatch):
    async def go():
        realtime._watch_session("legacy", "u", None)  # session-less legacy token
        realtime._watch_session("real", "u", "s")
        assert "legacy" not in realtime._watchers and "real" in realtime._watchers
        realtime._unwatch_session("real")
        assert "real" not in realtime._watchers
        monkeypatch.setattr(settings, "SOCKETIO_REVALIDATE_SECONDS", 0)  # switched off
        realtime._watch_session("off", "u", "s")
        assert "off" not in realtime._watchers

    asyncio.run(go())


def test_disconnect_logs_user_id_not_email(monkeypatch):
    @asynccontextmanager
    async def fake_session(sid):
        yield {"user_id": "u-123", "user_email": "leak@example.com"}

    monkeypatch.setattr(realtime.sio, "session", fake_session)
    with structlog.testing.capture_logs() as logs:
        asyncio.run(realtime.disconnect("sock1"))
    entry = next(e for e in logs if e["event"] == "Socket.IO user disconnected")
    assert entry["user_id"] == "u-123"
    assert "email" not in entry and "leak@example.com" not in str(logs)


def test_disconnect_cancels_watcher_even_if_session_lookup_fails(monkeypatch):
    @asynccontextmanager
    async def broken_session(sid):
        raise KeyError(sid)
        yield {}

    monkeypatch.setattr(settings, "SOCKETIO_REVALIDATE_SECONDS", 60)
    monkeypatch.setattr(realtime.sio, "session", broken_session)

    async def go():
        realtime._watch_session("gone", "u", "s")
        task = realtime._watchers["gone"]
        await realtime.disconnect("gone")
        assert "gone" not in realtime._watchers
        await asyncio.sleep(0)
        assert task.cancelled() or task.done()

    asyncio.run(go())
