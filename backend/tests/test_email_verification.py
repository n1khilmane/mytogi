"""SEC-10: email verification before password login (REQUIRE_EMAIL_VERIFICATION)."""
from datetime import datetime, timedelta, timezone

import pytest

from app import email_verification
from app.auth import hash_password
from app.config import settings
from app.models import EmailVerificationToken, User

PW = "correct-horse-battery"


@pytest.fixture()
def outbox(monkeypatch):
    """Pretend SMTP is configured and capture what would be sent."""
    sent = []
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "EMAIL_FROM", "Togi <no-reply@test>")
    monkeypatch.setattr(email_verification, "send_email", lambda to, subject, body: sent.append((to, subject, body)) or True)
    return sent


def _token_from(sent):
    body = sent[-1][2]
    return body.split("/verify-email?token=")[1].split()[0]


def _register(client, email="v@example.com"):
    return client.post("/api/auth/register", json={"email": email, "password": PW, "name": "V"})


def _login(client, email="v@example.com"):
    return client.post("/api/auth/login", json={"email": email, "password": PW})


def test_flag_off_unverified_user_can_log_in(client, db_session, outbox):
    assert _register(client).json() == {"status": "ok", "verificationRequired": False}
    assert _login(client).status_code == 200


def test_flag_on_blocks_login_until_verified(client, db_session, outbox, monkeypatch):
    monkeypatch.setattr(settings, "REQUIRE_EMAIL_VERIFICATION", True)
    assert _register(client).json()["verificationRequired"] is True
    blocked = _login(client)
    assert blocked.status_code == 403 and blocked.json()["detail"] == "email_not_verified"
    # wrong password still looks like any other wrong password
    wrong = client.post("/api/auth/login", json={"email": "v@example.com", "password": "nope-nope-nope"})
    assert wrong.status_code == 401

    assert client.post("/api/auth/verify-email", json={"token": _token_from(outbox)}).status_code == 200
    assert _login(client).status_code == 200


def test_verification_email_goes_to_the_dashboard_link(client, db_session, outbox):
    _register(client)
    to, subject, body = outbox[-1]
    assert to == "v@example.com" and "Verify" in subject
    assert f"{settings.FRONTEND_URL}/verify-email?token=" in body


def test_token_is_single_use_and_stored_hashed(client, db_session, outbox):
    _register(client)
    raw = _token_from(outbox)
    row = db_session.query(EmailVerificationToken).one()
    assert raw not in row.tokenHash and len(row.tokenHash) == 64
    assert client.post("/api/auth/verify-email", json={"token": raw}).status_code == 200
    assert client.post("/api/auth/verify-email", json={"token": raw}).status_code == 400


def test_expired_and_unknown_tokens_get_the_same_400(client, db_session, outbox):
    _register(client)
    raw = _token_from(outbox)
    db_session.query(EmailVerificationToken).update({"expiresAt": datetime.now(timezone.utc) - timedelta(minutes=1)})
    db_session.commit()
    expired = client.post("/api/auth/verify-email", json={"token": raw})
    unknown = client.post("/api/auth/verify-email", json={"token": "nope"})
    assert expired.status_code == unknown.status_code == 400
    assert expired.json() == unknown.json()
    assert db_session.query(User).one().emailVerifiedAt is None


def test_resend_sends_for_unverified_only_and_always_answers_the_same(client, db_session, outbox):
    _register(client)
    outbox.clear()
    db_session.add(User(email="done@example.com", name="D", passwordHash=hash_password(PW),
                        emailVerifiedAt=datetime.now(timezone.utc)))
    db_session.commit()
    answers = [client.post("/api/auth/resend-verification", json={"email": e})
               for e in ("v@example.com", "done@example.com", "ghost@example.com")]
    assert {a.status_code for a in answers} == {200}
    assert len({str(a.json()) for a in answers}) == 1
    assert [m[0] for m in outbox] == ["v@example.com"]


def test_without_smtp_nothing_is_sent_and_register_still_works(client, db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(email_verification, "send_email", lambda *a: sent.append(a))
    assert _register(client).status_code == 200
    assert sent == [] and db_session.query(EmailVerificationToken).count() == 0
    assert _login(client).status_code == 200


def test_consuming_a_token_marks_the_user_verified(db_session):
    from app.email_verification import consume_token, issue_token
    user = User(email="g@example.com", name="G", passwordHash=hash_password(PW))
    db_session.add(user)
    db_session.commit()
    assert consume_token(db_session, issue_token(db_session, user)).emailVerifiedAt is not None


def test_production_refuses_to_enforce_verification_without_smtp():
    from pydantic import ValidationError

    from app.config import Settings
    base = dict(DATABASE_URL="postgresql://x", JWT_SECRET="x" * 40, GOOGLE_CLIENT_ID="a",
                GOOGLE_CLIENT_SECRET="b", GOOGLE_REDIRECT_URI="http://x",
                TOKEN_ENCRYPTION_KEY=settings.TOKEN_ENCRYPTION_KEY, ENVIRONMENT="production")
    with pytest.raises(ValidationError, match="SMTP_HOST"):
        Settings(_env_file=None, REQUIRE_EMAIL_VERIFICATION=True, **base)
    Settings(_env_file=None, REQUIRE_EMAIL_VERIFICATION=True, SMTP_HOST="h", EMAIL_FROM="a@b.c", **base)
    Settings(_env_file=None, **base)
