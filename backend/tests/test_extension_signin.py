"""Chrome extension Google sign-in (replaces pasted JWTs). Sign-in only; never touches the
stored Gmail token; returns a revocable extension session."""
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from app.auth import hash_password
from app.config import settings
from app.models import AuthSession, User
from app.routes import auth as auth_routes

EXT_ID = "abcdefghijklmnopabcdefghijklmnop"
EXT_REDIRECT = f"https://{EXT_ID}.chromiumapp.org/"


class _FakeFlow:
    scopes_seen = []

    def __init__(self, scopes):
        self.scopes = scopes
        self.credentials = SimpleNamespace(token="id-only", refresh_token=None, expiry=None)

    @classmethod
    def from_client_config(cls, config, scopes, **kw):
        cls.scopes_seen.append(list(scopes))
        return cls(scopes)

    def authorization_url(self, **kw):
        return f"https://accounts.google.com/o/oauth2/auth?state={kw['state']}", kw["state"]

    def fetch_token(self, code):
        assert code == "good-code"


@pytest.fixture()
def google(monkeypatch):
    info = {"email": "ext@example.com", "verified_email": True, "name": "E"}

    class _Svc:
        def userinfo(self):
            return self

        def get(self):
            return self

        def execute(self):
            return dict(info)

    _FakeFlow.scopes_seen = []
    monkeypatch.setattr(auth_routes, "Flow", _FakeFlow)
    monkeypatch.setattr(auth_routes, "build", lambda *a, **kw: _Svc())
    monkeypatch.setattr(settings, "EXTENSION_IDS", EXT_ID)
    return info


def _sign_in(client):
    r = client.get("/api/auth/extension/start", params={"redirect_uri": EXT_REDIRECT}, follow_redirects=False)
    assert r.status_code in (302, 307), r.text
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    cb = client.get("/api/auth/google/callback", params={"code": "good-code", "state": state}, follow_redirects=False)
    loc = urlparse(cb.headers["location"])
    return loc, parse_qs(loc.fragment)


def _connected_user(db):
    u = User(email="ext@example.com", name="E", passwordHash=hash_password("pw"),
             googleAccessToken="gmail-access", googleRefreshToken="gmail-refresh")
    db.add(u)
    db.commit()
    return u


def test_signs_in_connected_user_with_extension_session(client, db_session, google):
    user = _connected_user(db_session)
    loc, frag = _sign_in(client)
    assert f"{loc.scheme}://{loc.netloc}/" == EXT_REDIRECT
    assert frag["token"] and frag["refreshToken"]
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {frag['token'][0]}"})
    assert me.status_code == 200 and me.json()["email"] == "ext@example.com"
    assert db_session.query(AuthSession).filter(AuthSession.userId == user.id).one().client == "extension"
    db_session.refresh(user)
    assert user.googleRefreshToken == "gmail-refresh"  # Gmail token untouched


def test_requests_identity_scopes_only(client, db_session, google):
    _connected_user(db_session)
    _sign_in(client)
    for scopes in _FakeFlow.scopes_seen:
        assert not any("gmail" in s or "calendar" in s for s in scopes)


def test_unknown_or_unconnected_account_must_sign_up_on_web(client, db_session, google):
    _, frag = _sign_in(client)
    assert frag == {"error": ["signup_required"]}
    db_session.add(User(email="ext@example.com", name="E", passwordHash=hash_password("pw")))
    db_session.commit()
    _, frag = _sign_in(client)
    assert frag == {"error": ["signup_required"]}
    assert db_session.query(AuthSession).count() == 0


def test_unverified_google_email_refused(client, db_session, google):
    _connected_user(db_session)
    google["verified_email"] = False
    _, frag = _sign_in(client)
    assert frag == {"error": ["google_email_unverified"]}


def test_only_allowlisted_extension_redirects(client, google):
    for bad in ("https://evil.example/", "https://otherextensionidxxxxxxxxxxxxxxx.chromiumapp.org/",
                f"https://{EXT_ID}.chromiumapp.org.evil.example/"):
        r = client.get("/api/auth/extension/start", params={"redirect_uri": bad}, follow_redirects=False)
        assert r.status_code == 400


def test_extension_session_refreshes_via_body(client, db_session, google):
    _connected_user(db_session)
    _, frag = _sign_in(client)
    r = client.post("/api/auth/refresh", json={"refreshToken": frag["refreshToken"][0]})
    assert r.status_code == 200 and r.json()["refreshToken"] != frag["refreshToken"][0]
