"""Revocable sessions (security audit: 7-day bearer tokens with no logout or revocation)."""
from datetime import datetime, timedelta, timezone

import jwt

from app.auth import create_access_token, hash_password
from app.config import settings
from app.models import AuthSession, User
from app.sessions import create_session


def _user(db, email="sess@example.com", pw="pw-123456"):
    u = User(email=email, name="S", passwordHash=hash_password(pw))
    db.add(u)
    db.commit()
    return u


def _login(client, email="sess@example.com", pw="pw-123456"):
    r = client.post("/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return r


def _me(client, token):
    return client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})


def test_login_issues_short_session_token_and_httponly_refresh_cookie(client, db_session):
    _user(db_session)
    r = _login(client)
    claims = jwt.decode(r.json()["token"], options={"verify_signature": False})
    assert claims["sid"]
    assert claims["exp"] - datetime.now(timezone.utc).timestamp() <= settings.ACCESS_TOKEN_TTL_MINUTES * 60 + 5
    cookie = r.headers["set-cookie"]
    assert "togi_refresh=" in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower()
    assert _me(client, r.json()["token"]).status_code == 200


def test_logout_revokes_this_device(client, db_session):
    _user(db_session)
    token = _login(client).json()["token"]
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 204
    assert _me(client, token).status_code == 401
    assert client.post("/api/auth/refresh").status_code == 401  # cookie cleared / session revoked


def test_logout_all_revokes_every_device(client, db_session):
    user = _user(db_session)
    web = _login(client).json()["token"]
    ext, _ = create_session(db_session, user, "extension")
    assert client.post("/api/auth/logout-all", headers={"Authorization": f"Bearer {web}"}).status_code == 204
    assert _me(client, web).status_code == 401
    assert _me(client, ext).status_code == 401


def test_cookie_refresh_rotates(client, db_session):
    _user(db_session)
    _login(client)
    old_cookie = client.cookies.get("togi_refresh")
    r = client.post("/api/auth/refresh")
    assert r.status_code == 200 and _me(client, r.json()["token"]).status_code == 200
    assert "refreshToken" not in r.json()  # web never sees the refresh token
    new_cookie = client.cookies.get("togi_refresh")
    assert new_cookie and new_cookie != old_cookie
    # A used refresh token is dead once the short grace window is over.
    db_session.query(AuthSession).update({"rotatedAt": datetime.now(timezone.utc) - timedelta(minutes=5)})
    db_session.commit()
    client.cookies.set("togi_refresh", old_cookie, path="/api/auth")
    assert client.post("/api/auth/refresh").status_code == 401


def test_body_refresh_for_extension(client, db_session):
    user = _user(db_session)
    _, refresh = create_session(db_session, user, "extension")
    r = client.post("/api/auth/refresh", json={"refreshToken": refresh})
    assert r.status_code == 200
    assert r.json()["refreshToken"] != refresh


def test_idle_session_expires(client, db_session):
    user = _user(db_session)
    access, refresh = create_session(db_session, user, "extension")
    db_session.query(AuthSession).update({"expiresAt": datetime.now(timezone.utc) - timedelta(seconds=1)})
    db_session.commit()
    assert _me(client, access).status_code == 401
    assert client.post("/api/auth/refresh", json={"refreshToken": refresh}).status_code == 401


def test_legacy_session_less_token_refused_unless_rollout_flag(client, db_session, monkeypatch):
    user = _user(db_session)
    legacy = create_access_token(str(user.id))
    assert _me(client, legacy).status_code == 401
    monkeypatch.setattr(settings, "ALLOW_LEGACY_TOKENS", True)
    assert _me(client, legacy).status_code == 200


def test_refresh_hash_only_stored(db_session):
    user = _user(db_session)
    _, refresh = create_session(db_session, user, "web")
    row = db_session.query(AuthSession).filter(AuthSession.userId == user.id).one()
    assert refresh not in row.refreshTokenHash and len(row.refreshTokenHash) == 64


def test_parallel_cookie_refresh_keeps_the_other_tabs_cookie(client, db_session):
    """Two web tabs send the same cookie at once: the second gets an access token from the
    grace window and no new cookie (the first tab already set it)."""
    _user(db_session)
    _login(client)
    old_cookie = client.cookies.get("togi_refresh")
    first = client.post("/api/auth/refresh")
    client.cookies.set("togi_refresh", old_cookie, path="/api/auth")
    second = client.post("/api/auth/refresh")
    assert first.status_code == 200 and second.status_code == 200
    assert "set-cookie" not in second.headers
    assert _me(client, second.json()["token"]).status_code == 200


def test_extension_grace_retry_gets_a_usable_refresh_token(client, db_session):
    """#137 item 6: the extension lost the first response (service worker killed). Its retry
    inside the grace window is re-issued a token, so it is not stranded once grace ends."""
    user = _user(db_session)
    _, refresh = create_session(db_session, user, "extension")
    first = client.post("/api/auth/refresh", json={"refreshToken": refresh})
    second = client.post("/api/auth/refresh", json={"refreshToken": refresh})
    assert first.status_code == 200 and second.status_code == 200
    kept = second.json()["refreshToken"]
    assert kept and kept != refresh
    assert _me(client, second.json()["token"]).status_code == 200
    # Well past the grace window, the re-issued token still renews the session.
    db_session.query(AuthSession).update({"rotatedAt": datetime.now(timezone.utc) - timedelta(minutes=5)})
    db_session.commit()
    third = client.post("/api/auth/refresh", json={"refreshToken": kept})
    assert third.status_code == 200 and third.json()["refreshToken"]


def test_refresh_limit_is_per_session_not_per_cookie_or_ip(client, db_session, monkeypatch):
    """#137 item 5: the bucket follows the session across token rotation, and a second
    session behind the same IP has its own budget."""
    from app import ratelimit
    from app.routes import auth as auth_routes
    monkeypatch.setattr(auth_routes, "REFRESH_LIMIT", "3/hour")
    monkeypatch.setattr(ratelimit.limiter, "enabled", True)
    user = _user(db_session)
    _, a = create_session(db_session, user, "extension")
    _, b = create_session(db_session, user, "extension")
    for _ in range(3):
        r = client.post("/api/auth/refresh", json={"refreshToken": a})
        assert r.status_code == 200
        a = r.json()["refreshToken"]  # rotated every time: a cookie-keyed bucket would never fill
    assert client.post("/api/auth/refresh", json={"refreshToken": a}).status_code == 429
    assert client.post("/api/auth/refresh", json={"refreshToken": b}).status_code == 200


def test_refresh_with_unknown_tokens_hits_the_ip_backstop(client, db_session, monkeypatch):
    from app import ratelimit
    from app.routes import auth as auth_routes
    monkeypatch.setattr(auth_routes, "REFRESH_INVALID_IP_LIMIT", "2/hour")
    monkeypatch.setattr(ratelimit.limiter, "enabled", True)
    codes = [client.post("/api/auth/refresh", json={"refreshToken": f"bogus-{i}"}).status_code for i in range(3)]
    assert codes == [401, 401, 429]


def test_logout_with_expired_access_token_still_revokes(client, db_session):
    _user(db_session)
    _login(client)
    expired = create_access_token(str(db_session.query(User).one().id), expires_delta=timedelta(seconds=-1))
    r = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 204
    assert client.post("/api/auth/refresh").status_code == 401  # session gone via the cookie


def test_extension_logout_by_refresh_token(client, db_session):
    user = _user(db_session)
    access, refresh = create_session(db_session, user, "extension")
    assert client.post("/api/auth/logout", json={"refreshToken": refresh}).status_code == 204
    assert _me(client, access).status_code == 401


def test_prune_removes_old_dead_sessions(db_session):
    from app.sessions import prune
    user = _user(db_session)
    create_session(db_session, user, "web")
    create_session(db_session, user, "web")
    old = datetime.now(timezone.utc) - timedelta(days=30)
    first = db_session.query(AuthSession).first()
    first.expiresAt = old
    db_session.commit()
    assert prune(db_session) == 1
    assert db_session.query(AuthSession).count() == 1
