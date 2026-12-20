"""SEC-2: alembic migrates with MIGRATION_DATABASE_URL when set, else DATABASE_URL."""
import os
import subprocess
import sys
from pathlib import Path

from app.config import Settings

BACKEND = Path(__file__).resolve().parents[1]
BAD_URL = "postgresql://nobody:nopass@127.0.0.1:1/nope"


def _alembic_current(env_overrides: dict) -> subprocess.CompletedProcess:
    env = {**os.environ, **env_overrides}
    return subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60,
    )


def test_setting_defaults_to_none():
    assert Settings(
        DATABASE_URL="postgresql://a@h/db", JWT_SECRET="x" * 16, GEMINI_API_KEY="k",
        TOKEN_ENCRYPTION_KEY=os.environ["TOKEN_ENCRYPTION_KEY"],
        GOOGLE_CLIENT_ID="a", GOOGLE_CLIENT_SECRET="b", GOOGLE_REDIRECT_URI="http://x/cb",
    ).MIGRATION_DATABASE_URL is None


def test_alembic_prefers_migration_url(_migrate_test_db):
    good = os.environ["DATABASE_URL"]
    # app URL is unreachable; only the migration URL works
    ok = _alembic_current({"DATABASE_URL": BAD_URL, "MIGRATION_DATABASE_URL": good})
    assert ok.returncode == 0, ok.stderr[-500:]


def test_alembic_falls_back_to_database_url(_migrate_test_db):
    good = os.environ["DATABASE_URL"]
    env = {k: v for k, v in os.environ.items() if k != "MIGRATION_DATABASE_URL"}
    res = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        cwd=BACKEND, env={**env, "DATABASE_URL": good}, capture_output=True, text=True, timeout=60,
    )
    assert res.returncode == 0, res.stderr[-500:]
    bad = _alembic_current({"DATABASE_URL": BAD_URL, "MIGRATION_DATABASE_URL": ""})
    assert bad.returncode != 0
