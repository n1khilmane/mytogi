"""SEC-5: account deletion, data export, Google disconnect.

The deletion test derives its table list from Base.metadata: it fills one row in EVERY table
(except the explicit GLOBAL_TABLES), deletes the account, and asserts all of them are gone.
A new table with user data therefore needs no test edit, and one the delete path misses fails here."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.auth import hash_password
from app.database import Base
from app.models import AuthSession, User
from app.routes import auth as auth_routes
from app.services import account as account_svc
from tests.factories import auth_headers, make_commitment, make_user

# Tables that hold no per-user data. A new table must be listed here or it is treated as
# user data and must be erased by delete_user_data.
GLOBAL_TABLES = {"users", "organizations", "llm_description_cache", "access_log"}


def _value(col, ctx):
    t = col.type
    if isinstance(t, postgresql.UUID) or isinstance(t, sa.Uuid):
        return uuid.uuid4()
    if isinstance(t, sa.Enum):
        return t.enums[0]
    if isinstance(t, sa.Boolean):
        return False
    if isinstance(t, (sa.Integer, sa.BigInteger)):
        return 1
    if isinstance(t, (sa.Float, sa.Numeric)):
        return 0.5
    if isinstance(t, sa.DateTime):
        return datetime.now(timezone.utc)
    if isinstance(t, sa.Date):
        return datetime.now(timezone.utc).date()
    if isinstance(t, postgresql.ARRAY):
        return []
    if isinstance(t, (sa.JSON, postgresql.JSONB)):
        return {}
    if isinstance(t, sa.LargeBinary):
        return b"x"
    s = uuid.uuid4().hex[:12]
    return s[: t.length] if getattr(t, "length", None) else s


def _populate(db, user, tables, inserted):
    """Insert one row into every table, parents first. Returns {table name: pk value}."""

    def fill(table):
        if table.name in inserted:
            return
        values = {}
        for col in table.columns:
            fks = list(col.foreign_keys)
            if col.name == "userId" or (col.name.endswith("UserId") and not col.foreign_keys):
                values[col.name] = user.id
            elif fks and fks[0].column.table.name == "users":
                values[col.name] = user.id if col.name in ("uploadedBy", "authorId") else None
            elif fks and not col.nullable:
                parent = fks[0].column.table
                fill(parent)
                values[col.name] = inserted[parent.name]
            elif col.primary_key or (not col.nullable and col.server_default is None and col.default is None):
                values[col.name] = _value(col, None)
        pk = [c for c in table.primary_key.columns][0]
        db.execute(table.insert().values(**values))
        inserted[table.name] = values[pk.name]

    for t in tables:
        fill(t)


def _stored_as_email_actor(db, user):
    db.execute(sa.text('UPDATE feedback_events SET actor = :e'), {"e": user.email})


@pytest.fixture()
def revoke_calls(monkeypatch):
    calls = []

    class _Resp:
        status_code = 200

    def fake_post(url, data=None, timeout=None, **kw):
        calls.append((url, data))
        return _Resp()

    monkeypatch.setattr(account_svc.requests, "post", fake_post)
    return calls


def _session_for(db, user, age=timedelta(0)):
    headers = auth_headers(user)
    sess = db.query(AuthSession).filter(AuthSession.userId == user.id).order_by(AuthSession.createdAt.desc()).first()
    sess.createdAt = datetime.now(timezone.utc) - age
    db.flush()
    return headers


def test_delete_removes_rows_in_every_table(client, db_session, revoke_calls):
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    other = make_user(db_session)
    tables = [t for t in Base.metadata.sorted_tables if t.name not in GLOBAL_TABLES]
    mine, theirs = {}, {}
    _populate(db_session, user, tables, mine)
    _populate(db_session, other, tables, theirs)
    _stored_as_email_actor(db_session, user)
    headers = auth_headers(user)  # creates auth_sessions row too (already populated, extra is fine)
    db_session.flush()
    uid, email = user.id, user.email

    # Every table with a userId column must be among those we filled.
    user_tables = {t.name for t in Base.metadata.sorted_tables if "userId" in t.c}
    assert user_tables <= set(mine)

    r = client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=headers)
    assert r.status_code == 204, r.text

    for t in tables:
        pk = list(t.primary_key.columns)[0]
        left = db_session.execute(sa.select(sa.func.count()).select_from(t).where(pk == mine[t.name])).scalar()
        assert left == 0, f"{t.name}: row survived account deletion"
        if "userId" in t.c:
            n = db_session.execute(sa.select(sa.func.count()).select_from(t).where(t.c.userId == uid)).scalar()
            assert n == 0, f"{t.name}: userId rows survived"
        # the other user's row is untouched
        kept = db_session.execute(sa.select(sa.func.count()).select_from(t).where(pk == theirs[t.name])).scalar()
        assert kept == 1, f"{t.name}: bystander row was deleted"
    assert db_session.execute(sa.select(sa.func.count()).select_from(User.__table__).where(User.id == uid)).scalar() == 0
    # no actor email left in the activity log
    assert db_session.execute(sa.text("SELECT count(*) FROM feedback_events WHERE actor = :e"), {"e": email}).scalar() == 0
    # Google revoke was called once with the refresh token
    assert revoke_calls == [(account_svc.GOOGLE_REVOKE_URL, {"token": "fake-refresh-token"})]
    # the old access token is dead
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_every_userid_table_is_in_metadata(db_session):
    """Catches tables created by migrations only (not in the models) that hold a userId."""
    rows = db_session.execute(sa.text(
        "SELECT table_name FROM information_schema.columns WHERE column_name = 'userId' AND table_schema = 'public'"
    )).all()
    assert {r[0] for r in rows} <= {t.name for t in Base.metadata.sorted_tables} | {"alembic_version"}


def test_delete_needs_correct_password(client, db_session, revoke_calls):
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    h = auth_headers(user)
    assert client.request("DELETE", "/api/auth/me", json={"password": "wrong"}, headers=h).status_code == 403
    assert client.request("DELETE", "/api/auth/me", json={}, headers=h).status_code == 403
    assert db_session.query(User).filter(User.id == user.id).count() == 1
    assert revoke_calls == []


def test_google_only_needs_phrase_and_recent_session(client, db_session, revoke_calls):
    user = make_user(db_session)  # no passwordHash
    old = _session_for(db_session, user, age=timedelta(hours=5))
    phrase = account_svc.CONFIRM_PHRASE
    uid = user.id
    r = client.request("DELETE", "/api/auth/me", json={"confirm": phrase}, headers=old)
    assert r.status_code == 403 and "Sign in again" in r.json()["detail"]
    fresh = _session_for(db_session, user)
    assert client.request("DELETE", "/api/auth/me", json={"confirm": "nope"}, headers=fresh).status_code == 403
    assert db_session.query(User).filter(User.id == user.id).count() == 1
    assert client.request("DELETE", "/api/auth/me", json={"confirm": phrase}, headers=fresh).status_code == 204
    assert db_session.query(User).filter(User.id == uid).count() == 0
    assert len(revoke_calls) == 1


def test_delete_proceeds_when_google_revoke_fails(client, db_session, monkeypatch):
    import requests

    def boom(*a, **kw):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(account_svc.requests, "post", boom)
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    uid = user.id
    r = client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=auth_headers(user))
    assert r.status_code == 204
    assert db_session.query(User).filter(User.id == uid).count() == 0


def test_refresh_after_delete_is_401(client, db_session, revoke_calls):
    """The extension clears its session on a 401 from /refresh (chrome-extension lib/session.ts)."""
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    from app.sessions import create_session
    _, refresh = create_session(db_session, user, "extension")
    h = auth_headers(user)
    assert client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=h).status_code == 204
    assert client.post("/api/auth/refresh", json={"refreshToken": refresh}).status_code == 401


def test_export_has_data_and_no_secrets(client, db_session, monkeypatch):
    user = make_user(db_session, passwordHash=hash_password("pw-123456"), hubspotApiKey="hub-secret")
    make_commitment(db_session, user)
    other = make_user(db_session)
    make_commitment(db_session, other)
    db_session.flush()

    class _NoClose:
        def __getattr__(self, name):
            return getattr(db_session, name)

        def close(self):
            pass

    monkeypatch.setattr(auth_routes, "SessionLocal", lambda: _NoClose())
    r = client.get("/api/auth/me/export", headers=auth_headers(user))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    body = json.loads(r.text)
    assert body["profile"]["email"] == user.email
    assert len(body["commitments"]) == 1
    assert {"tasks", "contacts", "contexts", "drafts", "followupDrafts"} <= set(body)
    # Interim scope (decision 006): the export says what it leaves out instead of claiming completeness.
    assert any("model_invocations" in item for item in body["notIncluded"])
    for secret in ("passwordHash", "googleAccessToken", "googleRefreshToken", "hubspotApiKey"):
        assert secret not in body["profile"]
    for needle in ("fake-refresh-token", "fake-access-token", "hub-secret", "pw-123456"):
        assert needle not in r.text
    assert client.get("/api/auth/me/export").status_code in (401, 403)



def test_disconnect_google_revokes_nulls_tokens_and_stops_scans(client, db_session, revoke_calls):
    user = make_user(db_session)
    user.googleTokenExpiry = datetime.now(timezone.utc)
    db_session.flush()
    r = client.post("/api/integrations/google/disconnect", headers=auth_headers(user))
    assert r.status_code == 200
    db_session.refresh(user)
    assert user.googleAccessToken is None and user.googleRefreshToken is None and user.googleTokenExpiry is None
    assert revoke_calls == [(account_svc.GOOGLE_REVOKE_URL, {"token": "fake-refresh-token"})]
    # the scan fan-out only picks users with a token
    picked = db_session.query(User).filter(User.id == user.id, User.googleAccessToken.isnot(None)).count()
    assert picked == 0
    assert client.get("/api/auth/me", headers=auth_headers(user)).json()["hasGoogleConnected"] is False
    # idempotent: second call has nothing to revoke
    assert client.post("/api/integrations/google/disconnect", headers=auth_headers(user)).status_code == 200
    assert len(revoke_calls) == 1


def test_audit_log_has_no_pii(client, db_session, revoke_calls):
    from structlog.testing import capture_logs
    user = make_user(db_session, passwordHash=hash_password("pw-123456"), name="Jane Secret")
    h = auth_headers(user)
    uid, email = str(user.id), user.email
    uhash = account_svc.user_hash(user.id)
    with capture_logs() as logs:
        assert client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=h).status_code == 204
    event = [e for e in logs if e["event"] == "account_deleted"]
    assert len(event) == 1
    blob = json.dumps(logs, default=str)
    assert uid not in blob and email not in blob and "Jane" not in blob
    assert event[0]["user_hash"] == uhash


def test_delete_erases_agent_tables(client, db_session, revoke_calls):
    # togi-agent owns these tables (own alembic), so they are not in Base.metadata and the
    # model-built test DB lacks them. Create the minimal shape prod has.
    db_session.execute(sa.text(
        'CREATE TABLE IF NOT EXISTS agent_chat_sessions (id uuid PRIMARY KEY, "userId" uuid NOT NULL)'))
    db_session.execute(sa.text(
        'CREATE TABLE IF NOT EXISTS agent_chat_messages (id uuid PRIMARY KEY, '
        '"sessionId" uuid NOT NULL REFERENCES agent_chat_sessions(id) ON DELETE CASCADE)'))
    db_session.execute(sa.text(
        'CREATE TABLE IF NOT EXISTS agent_actions (id uuid PRIMARY KEY, '
        '"sessionId" uuid NOT NULL REFERENCES agent_chat_sessions(id) ON DELETE CASCADE, '
        '"messageId" uuid REFERENCES agent_chat_messages(id))'))
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    other = make_user(db_session)
    for owner in (user, other):
        s, m = uuid.uuid4(), uuid.uuid4()
        db_session.execute(sa.text('INSERT INTO agent_chat_sessions VALUES (:s, :u)'), {"s": s, "u": owner.id})
        db_session.execute(sa.text('INSERT INTO agent_chat_messages VALUES (:m, :s)'), {"m": m, "s": s})
        db_session.execute(sa.text('INSERT INTO agent_actions VALUES (:a, :s, :m)'),
                           {"a": uuid.uuid4(), "s": s, "m": m})
    db_session.flush()
    uid, oid = user.id, other.id

    r = client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=auth_headers(user))
    assert r.status_code == 204
    count = 'SELECT count(*) FROM agent_chat_sessions WHERE "userId" = :u'
    assert db_session.execute(sa.text(count), {"u": uid}).scalar() == 0
    assert db_session.execute(sa.text(count), {"u": oid}).scalar() == 1
    assert db_session.execute(sa.text("SELECT count(*) FROM agent_actions")).scalar() == 1
    assert db_session.execute(sa.text("SELECT count(*) FROM agent_chat_messages")).scalar() == 1


def test_disconnect_keeps_tokens_when_google_revoke_fails(client, db_session, monkeypatch):
    import requests

    def boom(*a, **kw):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(account_svc.requests, "post", boom)
    user = make_user(db_session)
    r = client.post("/api/integrations/google/disconnect", headers=auth_headers(user))
    assert r.status_code == 502
    db_session.refresh(user)
    assert user.googleRefreshToken is not None  # user can retry


def test_access_log_survives_account_deletion(client, db_session, revoke_calls):
    from app.models import AccessLog
    from app.ratelimit import limiter
    limiter.reset()  # DELETE /me is rate-limited per IP; this module already spent the budget
    user = make_user(db_session, passwordHash=hash_password("pw-123456"))
    db_session.add(AccessLog(actorUserId=user.id, subjectUserId=uuid.uuid4(), endpoint="/x"))
    db_session.add(AccessLog(actorUserId=uuid.uuid4(), subjectUserId=user.id, endpoint="/y"))
    db_session.flush()
    uid = user.id
    r = client.request("DELETE", "/api/auth/me", json={"password": "pw-123456"}, headers=auth_headers(user))
    assert r.status_code == 204
    trail = db_session.query(AccessLog).filter(
        (AccessLog.actorUserId == uid) | (AccessLog.subjectUserId == uid)).count()
    assert trail == 2
