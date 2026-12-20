"""Encrypt / rotate / decrypt stored Google and HubSpot credentials (app/crypto.py).

Runs AFTER the new code is live (scripts/deploy.sh calls it once the containers are up), never
as an Alembic migration: old code must not meet ciphertext, or it would refresh with it, get
invalid_grant and wipe the user's Google connection.

    python scripts/encrypt_credentials.py            # plaintext -> ciphertext (idempotent)
    python scripts/encrypt_credentials.py --rotate   # re-encrypt everything with the FIRST key
    python scripts/encrypt_credentials.py --decrypt  # back to plaintext (before an app rollback)
    python scripts/encrypt_credentials.py --check    # read-only: exit 1 if any plaintext/undecryptable row

Each row is updated only if the column still holds the value just read, so a token the app
refreshed meanwhile is never overwritten. Prints counts only, never values.
"""
import argparse
import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.crypto import PREFIX, _fernet, decrypt_secret, encrypt_secret  # noqa: E402
from app.database import SessionLocal  # noqa: E402

COLUMNS = ("googleAccessToken", "googleRefreshToken", "hubspotApiKey")


def _transform(mode: str, value: str):
    """New stored value, or None when the value needs no change."""
    encrypted = value.startswith(PREFIX)
    if mode == "encrypt":
        return None if encrypted else encrypt_secret(value)
    if mode == "decrypt":
        return decrypt_secret(value) if encrypted else None
    # rotate: re-encrypt under the first key (MultiFernet.rotate); plaintext gets encrypted
    if not encrypted:
        return encrypt_secret(value)
    rotated = PREFIX + _fernet().rotate(value[len(PREFIX):].encode()).decode()
    return None if rotated == value else rotated


def check() -> int:
    """Read-only audit. Counts plaintext rows and rows no configured key opens; 1 if either > 0."""
    db = SessionLocal()
    plaintext = undecryptable = 0
    try:
        for col in COLUMNS:
            rows = db.execute(text(f'SELECT id, "{col}" FROM users WHERE "{col}" IS NOT NULL')).fetchall()
            for _user_id, value in rows:
                if not value.startswith(PREFIX):
                    plaintext += 1
                    continue
                try:
                    decrypt_secret(value)
                except Exception:
                    undecryptable += 1
    finally:
        db.close()
    print(f"check: {plaintext} plaintext, {undecryptable} undecryptable")
    return 1 if plaintext or undecryptable else 0


def run(mode: str) -> int:
    db = SessionLocal()
    changed = failed = 0
    try:
        for col in COLUMNS:
            rows = db.execute(text(f'SELECT id, "{col}" FROM users WHERE "{col}" IS NOT NULL')).fetchall()
            for user_id, value in rows:
                try:
                    new = _transform(mode, value)
                except Exception:  # undecryptable under the configured keys
                    failed += 1
                    print(f"cannot {mode} {col} for user {user_id}", file=sys.stderr)
                    continue
                if new is None:
                    continue
                res = db.execute(
                    text(f'UPDATE users SET "{col}" = :new WHERE id = :id AND "{col}" = :old'),
                    {"new": new, "id": user_id, "old": value},
                )
                changed += res.rowcount
            db.commit()
    finally:
        db.close()
    print(f"{mode}: {changed} value(s) rewritten, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--rotate", action="store_true")
    g.add_argument("--decrypt", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        sys.exit(check())
    sys.exit(run("rotate" if a.rotate else "decrypt" if a.decrypt else "encrypt"))
