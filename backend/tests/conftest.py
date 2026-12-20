"""Pytest configuration and shared fixtures.

Environment MUST be pinned before any `app.*` import: `app.config.Settings()`
reads env at import time and `app.database` builds its engine from it, so the
overrides below are what keep the suite off a developer's real .env DATABASE_URL
and off the real Gemini key.

DB-backed fixtures (db_session / client / test_user) need the test Postgres:
    docker compose -f docker-compose.test.yml up -d
When it is unreachable those tests skip (unless REQUIRE_TEST_DB=1, e.g. in CI,
which turns the skip into a hard failure). Pure unit tests are unaffected.
"""
import os
import sys

# Add backend app to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://togi:test_password@localhost:15433/togi_test",
)
# Refuse to run destructive DDL against anything that isn't obviously a test DB.
assert "test" in TEST_DATABASE_URL, (
    f"TEST_DATABASE_URL must point at a *test* database, got {TEST_DATABASE_URL!r}"
)

# Hard overrides — intentionally NOT setdefault for the dangerous ones.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
# Non-empty (genai.Client raises on "" at import) but invalid: an unpatched
# _generate call fails loudly with an auth error and can never bill the real key.
os.environ["GEMINI_API_KEY"] = "invalid-test-key-never-billed"
os.environ["MOCK_GEMINI"] = "false"  # replay tests patch _generate directly; MOCK_GEMINI=true would skip invocation capture
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("JWT_SECRET", "test_secret_for_pytest_only")
# Fernet key for app.crypto (dummy, base64 of a fixed 32-byte string).
os.environ.setdefault("TOKEN_ENCRYPTION_KEY", "dGVzdC1rZXktZm9yLXB5dGVzdC1vbmx5LTMyYnl0ZXM=")
os.environ.setdefault("GOOGLE_CLIENT_ID", "test-client-id")
os.environ.setdefault("GOOGLE_CLIENT_SECRET", "test-client-secret")
os.environ.setdefault("GOOGLE_REDIRECT_URI", "http://localhost/oauth/callback")

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

_engine = None
_TestSessionLocal = None


def _get_engine():
    global _engine, _TestSessionLocal
    if _engine is None:
        _engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
        _TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    return _engine


@pytest.fixture(scope="session")
def _migrate_test_db():
    """Build the test schema ONCE per session.

    Since rollout 03 the Alembic chain CAN bootstrap an empty DB (000_baseline
    root); create_all is kept here purely for speed (one DDL pass vs 30+
    migrations per session). Pre-create the one enum type models declare with
    create_type=False, run Base.metadata.create_all, and stamp head so the DB
    reads as current to anything consulting alembic_version.
    """
    engine = _get_engine()
    try:
        conn = engine.connect()
        conn.close()
    except Exception as exc:
        if os.environ.get("REQUIRE_TEST_DB") == "1":
            pytest.fail(f"REQUIRE_TEST_DB=1 but test Postgres unreachable: {exc}")
        pytest.skip(
            "Test Postgres unreachable — start it with "
            "`docker compose -f docker-compose.test.yml up -d`"
        )

    if os.environ.get("TEST_DB_PREBUILT") == "1":
        # Schema already built by `alembic upgrade head` as the owner role (SEC-2): the test
        # role is DML-only, so it can neither create_all nor stamp. Used to prove the suite
        # passes as togi_app (docs: scripts/db_roles.sql).
        yield
        return

    from sqlalchemy import text

    import app.models  # noqa: F401 — registers all models on Base.metadata
    from app.database import Base
    from app.models import CommitmentType

    enum_values = ", ".join(f"'{v.value}'" for v in CommitmentType)
    with engine.begin() as bootstrap_conn:
        bootstrap_conn.execute(text(
            "DO $$ BEGIN "
            f"CREATE TYPE commitmenttype AS ENUM ({enum_values}); "
            "EXCEPTION WHEN duplicate_object THEN NULL; END $$;"
        ))
    Base.metadata.create_all(bind=engine)

    from alembic.config import Config

    from alembic import command

    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cfg = Config(os.path.join(backend_dir, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(backend_dir, "alembic"))
    command.stamp(cfg, "head")
    yield


@pytest.fixture()
def db_session(_migrate_test_db):
    """One test = one outer transaction, rolled back at teardown. A SAVEPOINT
    absorbs in-code session.commit() calls so state never leaks between tests."""
    engine = _get_engine()
    connection = engine.connect()
    outer_txn = connection.begin()
    session = _TestSessionLocal(bind=connection)
    session.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(sess, txn):
        if txn.nested and not txn._parent.nested:
            sess.begin_nested()

    yield session

    session.close()
    if outer_txn.is_active:
        outer_txn.rollback()
    connection.close()


@pytest.fixture()
def client(db_session):
    """FastAPI TestClient sharing the test transaction via get_db override."""
    from fastapi.testclient import TestClient

    from app.database import get_db
    from app.main import app

    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture(autouse=True)
def _feedback_team_reset(monkeypatch):
    """Feedback team = FEEDBACK_TEAM_USER_IDS; make_user() appends @example.com users.
    Start every test with an empty list (monkeypatch restores it afterwards)."""
    from app.config import settings
    monkeypatch.setattr(settings, "FEEDBACK_TEAM_USER_IDS", "")


@pytest.fixture(autouse=True)
def _rate_limits_reset():
    """The limiter's in-memory counters are process-wide: auth tests share one client IP and
    would trip AUTH_LIMIT (10/15min) across the suite."""
    from app.ratelimit import limiter
    limiter.reset()


@pytest.fixture()
def test_user(db_session):
    from tests.factories import make_user

    user = make_user(db_session)
    db_session.commit()
    return user
