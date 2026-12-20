"""Identity binding (security audit leads 2 and 3).

- Emails are canonical (trimmed, lowercased) so a case variant cannot become a second account.
- Google sign-in never attaches to a password account that was not linked to Google.
  Linking happens only from an authenticated "connect Google" (signed state).
- Google identities must be verified."""
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import func

from app.auth import hash_password
from app.models import User
from app.routes import auth as auth_routes
from tests.factories import token_for


def _bearer(user):
    return {"Authorization": f"Bearer {token_for(user)}"}


class _FakeFlow:
    """Stands in for google_auth_oauthlib Flow; records the state it was built with."""

    def __init__(self):
        self.credentials = SimpleNamespace(token="g-access", refresh_token="g-refresh", expiry=None)

    @classmethod
    def from_client_config(cls, *a, **kw):
        return cls()

    def authorization_url(self, **kw):
        state = kw.get("state", "")
        return f"https://accounts.google.com/o/oauth2/auth?state={state}", state

    def fetch_token(self, code):
        assert code == "good-code"


@pytest.fixture()
def google(monkeypatch):
    """Configure what Google's userinfo returns for the callback."""
    info = {"email": "new@example.test", "verified_email": True, "name": "N"}

    class _Svc:
        def userinfo(self):
            return self

        def get(self):
            return self

        def execute(self):
            return dict(info)

    monkeypatch.setattr(auth_routes, "Flow", _FakeFlow)
    monkeypatch.setattr(auth_routes, "build", lambda *a, **kw: _Svc())
    return info


def _start(client, headers=None):
    """GET /api/auth/google like the web app does; the client keeps the nonce cookie."""
    url = client.get("/api/auth/google", headers=headers or {}).json()["url"]
    return parse_qs(urlparse(url).query)["state"][0]


def _callback(client, state=None):
    if state is None:
        state = _start(client)
    params = {"code": "good-code", "state": state}
    return client.get("/api/auth/google/callback", params=params, follow_redirects=False)


def _redirect_query(resp):
    """Query and fragment of the redirect target, merged (the token travels in the fragment)."""
    assert resp.status_code in (302, 307), resp.text
    loc = urlparse(resp.headers["location"])
    return {**parse_qs(loc.query), **parse_qs(loc.fragment)}


# --- email canonicalization -------------------------------------------------

def test_register_stores_canonical_email(client, db_session):
    r = client.post("/api/auth/register", json={"email": "Mixed@Example.COM","password": "pw-1234567890", "name": "M"})
    assert r.status_code == 200, r.text
    assert db_session.query(User).filter(User.email == "mixed@example.com").count() == 1


def test_register_case_variant_of_existing_creates_nothing(client, db_session):
    db_session.add(User(email="team@example.com", name="T", passwordHash=hash_password("x")))
    db_session.commit()
    r = client.post("/api/auth/register", json={"email": "Team@Example.com", "password": "pw-1234567890", "name": "E"})
    assert r.status_code == 200  # same generic answer as a fresh email (SEC-10)
    assert db_session.query(User).filter(func.lower(User.email) == "team@example.com").count() == 1


def test_login_is_case_insensitive(client, db_session):
    db_session.add(User(email="caser@example.com", name="C", passwordHash=hash_password("pw-123456")))
    db_session.commit()
    r = client.post("/api/auth/login", json={"email": "CaseR@Example.com", "password": "pw-123456"})
    assert r.status_code == 200


# --- Google callback --------------------------------------------------------

def test_callback_rejects_unverified_google_email(client, db_session, google):
    google["verified_email"] = False
    q = _redirect_query(_callback(client))
    assert "token" not in q and q.get("error") == ["google_email_unverified"]
    assert db_session.query(User).filter(User.email == "new@example.test").first() is None


def test_callback_creates_new_google_user(client, db_session, google):
    q = _redirect_query(_callback(client))
    assert "token" in q
    user = db_session.query(User).filter(User.email == "new@example.test").one()
    assert user.googleRefreshToken == "g-refresh"


def test_google_owner_claims_unverified_password_account(client, db_session, google):
    """Pre-registration squat: someone registered the victim's email with a password first.
    Google proves the real owner: the account is theirs, the squatter's password is gone."""
    squat = User(email="new@example.test", name="Pre", passwordHash=hash_password("attacker-pw"))
    db_session.add(squat)
    db_session.commit()
    q = _redirect_query(_callback(client))
    assert "token" in q
    db_session.refresh(squat)
    assert squat.passwordHash is None
    assert squat.googleRefreshToken == "g-refresh"
    assert squat.googleLinkedAt is not None
    r = client.post("/api/auth/login", json={"email": "new@example.test", "password": "attacker-pw"})
    assert r.status_code in (401, 422)


def test_claim_wipes_squatter_settings(client, db_session, google):
    """#137 item 1: a planted HubSpot key and identity aliases must not survive the claim."""
    squat = User(
        email="new@example.test", name="Pre", passwordHash=hash_password("attacker-pw"),
        hubspotApiKey="attacker-key", hubspotPortalId="999", displayName="Evil",
        nameVariations=["evil"], emailAliases=["evil@attacker.test"], organizationDomains=["attacker.test"],
    )
    db_session.add(squat)
    db_session.commit()
    assert "token" in _redirect_query(_callback(client))
    db_session.refresh(squat)
    assert squat.hubspotApiKey is None and squat.hubspotPortalId is None
    assert "evil@attacker.test" not in (squat.emailAliases or [])
    assert "attacker.test" not in (squat.organizationDomains or [])
    assert "evil" not in (squat.nameVariations or [])
    assert squat.displayName != "Evil"


def test_lapsed_google_link_is_not_a_claim(client, db_session, google):
    """#137 item 2: tokens gone after a revoke (or undecryptable) must not look 'never linked'."""
    from datetime import datetime, timezone
    user = User(email="new@example.test", name="L", passwordHash=hash_password("pw-123456"),
                hubspotApiKey="mine", googleLinkedAt=datetime.now(timezone.utc))
    db_session.add(user)
    db_session.commit()
    assert "token" in _redirect_query(_callback(client))
    db_session.refresh(user)
    assert user.passwordHash is not None
    assert user.hubspotApiKey == "mine"
    assert user.googleRefreshToken == "g-refresh"


def test_callback_reauth_of_already_linked_account(client, db_session, google):
    user = User(email="new@example.test", name="L", passwordHash=hash_password("pw"),
                googleAccessToken="old", googleRefreshToken="old-r", googleLinkedAt=datetime.now(timezone.utc))
    db_session.add(user)
    db_session.commit()
    q = _redirect_query(_callback(client))
    assert "token" in q
    db_session.refresh(user)
    assert user.googleRefreshToken == "g-refresh"


def test_authenticated_connect_links_password_account(client, db_session, google):
    user = User(email="new@example.test", name="P", passwordHash=hash_password("pw"))
    db_session.add(user)
    db_session.commit()
    state = _start(client, _bearer(user))
    q = _redirect_query(_callback(client, state=state))
    assert "token" in q
    db_session.refresh(user)
    assert user.googleRefreshToken == "g-refresh"


def test_connect_rejects_different_google_account(client, db_session, google):
    user = User(email="owner@example.test", name="O", passwordHash=hash_password("pw"))
    db_session.add(user)
    db_session.commit()
    state = _start(client, _bearer(user))
    q = _redirect_query(_callback(client, state=state))  # Google says new@example.test
    assert "token" not in q and q.get("error") == ["google_account_mismatch"]
    db_session.refresh(user)
    assert user.googleRefreshToken is None


def test_link_state_is_not_an_access_token(client, db_session):
    user = User(email="st@example.test", name="S", passwordHash=hash_password("pw"))
    db_session.add(user)
    db_session.commit()
    state = _start(client, _bearer(user))
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {state}"}).status_code == 401


# --- state binding (login CSRF) and token delivery ------------------------

def test_callback_without_state_is_rejected(client, db_session, google):
    r = client.get("/api/auth/google/callback", params={"code": "good-code"}, follow_redirects=False)
    q = _redirect_query(r)
    assert "token" not in q and q.get("error") == ["google_state_invalid"]
    assert db_session.query(User).filter(User.email == "new@example.test").first() is None


def test_state_from_another_browser_is_rejected(client, db_session, google):
    """Login CSRF: the attacker starts the flow, the victim's browser finishes it."""
    state = _start(client)
    client.cookies.clear()  # victim's browser never got the nonce cookie
    q = _redirect_query(_callback(client, state=state))
    assert "token" not in q and q.get("error") == ["google_state_invalid"]


def test_link_state_cannot_be_completed_by_another_browser(client, db_session, google):
    """Attacker logged into a pre-registered copy of the victim's email must not be able to
    hand their connect link to the victim."""
    attacker = User(email="new@example.test", name="A", passwordHash=hash_password("pw"))
    db_session.add(attacker)
    db_session.commit()
    state = _start(client, _bearer(attacker))
    client.cookies.clear()
    q = _redirect_query(_callback(client, state=state))
    assert q.get("error") == ["google_state_invalid"]
    db_session.refresh(attacker)
    assert attacker.googleRefreshToken is None


def test_token_is_delivered_in_fragment_not_query(client, db_session, google):
    r = _callback(client)
    loc = urlparse(r.headers["location"])
    assert "token" not in parse_qs(loc.query)
    assert "token" in parse_qs(loc.fragment)
    assert any(c.startswith("togi_refresh=") for c in r.headers.get_list("set-cookie"))


def test_nonce_cookie_is_single_use(client, db_session, google):
    state = _start(client)
    assert "token" in _redirect_query(_callback(client, state=state))
    q = _redirect_query(_callback(client, state=state))
    assert q.get("error") == ["google_state_invalid"]
