"""SEC-10: password minimum, common-password blocklist, generic register/login errors."""
import pytest

from app.auth import hash_password
from app.models import User
from app.password_policy import MIN_PASSWORD_LENGTH, is_common_password, validate_password

GOOD = "correct-horse-battery"


def _register(client, email="new@example.com", password=GOOD):
    return client.post("/api/auth/register", json={"email": email, "password": password, "name": "N"})


def test_minimum_length_is_ten():
    assert MIN_PASSWORD_LENGTH == 10
    with pytest.raises(ValueError, match="at least 10"):
        validate_password("short-123")
    assert validate_password("exactly-10") == "exactly-10"


@pytest.mark.parametrize("pw", ["password123", "Password1234", "qwertyuiop", "iloveyou123", "Passw0rd!!!!!"])
def test_common_passwords_are_refused(pw):
    assert is_common_password(pw)
    with pytest.raises(ValueError, match="too common"):
        validate_password(pw)


def test_uncommon_password_passes():
    assert not is_common_password(GOOD)


def test_register_rejects_short_and_common_passwords(client, db_session):
    assert _register(client, password="short").status_code == 422
    r = _register(client, password="password123")
    assert r.status_code == 422
    assert "too common" in str(r.json()["detail"])
    assert db_session.query(User).filter(User.email == "new@example.com").first() is None


def test_register_response_is_identical_for_new_and_existing_email(client, db_session):
    new = _register(client, "fresh@example.com")
    db_session.add(User(email="taken@example.com", name="T", passwordHash=hash_password(GOOD)))
    db_session.commit()
    taken = _register(client, "taken@example.com")
    assert new.status_code == taken.status_code == 200
    assert new.json() == taken.json()
    assert "token" not in new.json() and "user" not in new.json()
    assert "set-cookie" not in new.headers and "set-cookie" not in taken.headers


def test_register_existing_email_does_not_touch_the_account(client, db_session):
    db_session.add(User(email="taken@example.com", name="T", passwordHash=hash_password(GOOD)))
    db_session.commit()
    _register(client, "taken@example.com", "another-long-password")
    r = client.post("/api/auth/login", json={"email": "taken@example.com", "password": GOOD})
    assert r.status_code == 200


def test_login_errors_do_not_reveal_whether_the_account_exists(client, db_session):
    db_session.add(User(email="real@example.com", name="R", passwordHash=hash_password(GOOD)))
    db_session.add(User(email="googleonly@example.com", name="G"))  # no password
    db_session.commit()
    wrong = client.post("/api/auth/login", json={"email": "real@example.com", "password": "wrong-password"})
    missing = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-password"})
    google = client.post("/api/auth/login", json={"email": "googleonly@example.com", "password": "wrong-password"})
    assert wrong.status_code == missing.status_code == google.status_code == 401
    assert wrong.json() == missing.json() == google.json()
