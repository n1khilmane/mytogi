"""Google/HubSpot credentials are encrypted at rest (security audit hardening)."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from app import crypto
from app.config import settings
from app.models import User
from tests.factories import make_user


def _raw(db, user, column):
    return db.execute(text(f'SELECT "{column}" FROM users WHERE id = :id'), {"id": user.id}).scalar()


def test_tokens_are_ciphertext_in_db_and_plain_via_orm(db_session):
    user = make_user(db_session)
    user.googleAccessToken, user.googleRefreshToken, user.hubspotApiKey = "ya29.plain", "1//refresh", "pat-x"
    db_session.commit()
    for col, plain in (("googleAccessToken", "ya29.plain"), ("googleRefreshToken", "1//refresh"), ("hubspotApiKey", "pat-x")):
        stored = _raw(db_session, user, col)
        assert stored.startswith(crypto.PREFIX) and plain not in stored
    db_session.expire_all()
    fresh = db_session.get(User, user.id)
    assert (fresh.googleAccessToken, fresh.googleRefreshToken, fresh.hubspotApiKey) == ("ya29.plain", "1//refresh", "pat-x")


def test_legacy_plaintext_still_readable(db_session):
    user = make_user(db_session)
    db_session.commit()
    db_session.execute(text('UPDATE users SET "googleRefreshToken" = :v WHERE id = :id'), {"v": "legacy-plain", "id": user.id})
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(User, user.id).googleRefreshToken == "legacy-plain"


def test_none_stays_none(db_session):
    user = make_user(db_session)
    user.googleAccessToken = user.googleRefreshToken = None
    db_session.commit()
    assert _raw(db_session, user, "googleRefreshToken") is None


def test_key_rotation_reads_old_ciphertext(monkeypatch):
    old = crypto.encrypt_secret("secret")
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", f"{Fernet.generate_key().decode()},{settings.TOKEN_ENCRYPTION_KEY}")
    crypto._fernet.cache_clear()
    try:
        assert crypto.decrypt_secret(old) == "secret"
    finally:
        monkeypatch.undo()
        crypto._fernet.cache_clear()


def test_missing_key_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", "")
    crypto._fernet.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            crypto.encrypt_secret("x")
    finally:
        monkeypatch.undo()
        crypto._fernet.cache_clear()


def test_encrypt_is_idempotent():
    once = crypto.encrypt_secret("v")
    assert crypto.encrypt_secret(once) == once


def test_wrong_key_reads_as_not_connected(db_session, monkeypatch):
    user = make_user(db_session)
    user.googleRefreshToken = "1//refresh"
    db_session.commit()
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    crypto._fernet.cache_clear()
    try:
        db_session.expire_all()
        assert db_session.get(User, user.id).googleRefreshToken is None
    finally:
        monkeypatch.undo()
        crypto._fernet.cache_clear()


@pytest.mark.parametrize("bad", ["", "GENERATE_FERNET_KEY_HERE", "short"])
def test_settings_reject_bad_key(bad):
    from pydantic import ValidationError

    from app.config import Settings
    with pytest.raises(ValidationError):
        Settings(TOKEN_ENCRYPTION_KEY=bad)


def test_post_deploy_script_encrypt_rotate_decrypt(db_session, monkeypatch):
    """scripts/encrypt_credentials.py: plaintext -> ciphertext, rotation to the first key,
    decrypt for rollback; conditional writes never clobber a concurrently refreshed value."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "encrypt_credentials", Path(__file__).resolve().parents[1] / "scripts" / "encrypt_credentials.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "SessionLocal", lambda: _NoClose(db_session))

    user = make_user(db_session)
    db_session.commit()
    db_session.execute(text('UPDATE users SET "googleRefreshToken" = :v WHERE id = :id'), {"v": "plain-r", "id": user.id})
    db_session.commit()

    assert mod.check() == 1  # plaintext present
    assert mod.run("encrypt") == 0
    assert mod.check() == 0
    enc = _raw(db_session, user, "googleRefreshToken")
    assert enc.startswith(crypto.PREFIX)
    assert mod.run("encrypt") == 0 and _raw(db_session, user, "googleRefreshToken") == enc  # idempotent

    new_key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "TOKEN_ENCRYPTION_KEY", f"{new_key},{settings.TOKEN_ENCRYPTION_KEY}")
    crypto._fernet.cache_clear()
    try:
        assert mod.run("rotate") == 0
        rotated = _raw(db_session, user, "googleRefreshToken")
        assert rotated != enc
        assert Fernet(new_key).decrypt(rotated[len(crypto.PREFIX):].encode()) == b"plain-r"  # new key alone opens it
        assert mod.run("decrypt") == 0
        assert _raw(db_session, user, "googleRefreshToken") == "plain-r"
    finally:
        monkeypatch.undo()
        crypto._fernet.cache_clear()


def test_check_counts_undecryptable(db_session, monkeypatch, capsys):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "encrypt_credentials", Path(__file__).resolve().parents[1] / "scripts" / "encrypt_credentials.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "SessionLocal", lambda: _NoClose(db_session))
    user = make_user(db_session)
    db_session.commit()
    other = Fernet.generate_key().decode()
    bad = crypto.PREFIX + Fernet(other).encrypt(b"x").decode()
    db_session.execute(text('UPDATE users SET "googleRefreshToken" = :v WHERE id = :id'), {"v": bad, "id": user.id})
    db_session.commit()
    assert mod.check() == 1
    assert "1 undecryptable" in capsys.readouterr().out


class _NoClose:
    """Script session wrapper: share the test transaction, ignore close()."""

    def __init__(self, s):
        self._s = s

    def __getattr__(self, name):
        return getattr(self._s, name)

    def close(self):
        pass
