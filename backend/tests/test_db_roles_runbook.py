"""SEC-2: scripts/db_roles.sql creates least-privilege roles, moves ownership, and is idempotent.

Needs psql on PATH and a superuser TEST_DATABASE_URL (the CI service container is one); skipped
otherwise, e.g. when the suite runs as togi_app. Creates roles togi_owner/togi_app/togi_readonly
in the test cluster (cluster-global) and a throwaway database; it resets those roles' passwords.
"""
import os
import shutil
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import pytest

SQL = Path(__file__).resolve().parents[2] / "scripts" / "db_roles.sql"
PWS = {"owner": "o" * 24, "app": "a" * 24, "ro": "r" * 24}


def _url():
    return urlparse(os.environ["TEST_DATABASE_URL"])


def _connect(dbname, user=None, password=None):
    u = _url()
    return psycopg2.connect(
        host=u.hostname, port=u.port or 5432, dbname=dbname,
        user=user or u.username, password=password if user else u.password,
    )


def _run_runbook(dbname):
    u = _url()
    script = "".join(f"\\set {k}_pw '{v}'\n" for k, v in PWS.items()) + SQL.read_text()
    env = {**os.environ, "PGPASSWORD": u.password or ""}
    return subprocess.run(
        ["psql", "-X", "-q", "-h", u.hostname, "-p", str(u.port or 5432), "-U", u.username,
         "-d", dbname, "-v", "ON_ERROR_STOP=1"],
        input=script, env=env, capture_output=True, text=True, timeout=60,
    )


@pytest.fixture()
def scratch_db():
    if shutil.which("psql") is None:
        pytest.skip("psql not installed")
    try:
        conn = _connect(_url().path.lstrip("/"))
    except Exception:
        pytest.skip("test Postgres unreachable")
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        if not cur.fetchone()[0]:
            pytest.skip("needs a superuser TEST_DATABASE_URL")
    name = f"togi_roles_runbook_test_{uuid.uuid4().hex[:8]}"
    with conn.cursor() as cur:
        cur.execute(f'CREATE DATABASE "{name}"')
    db = _connect(name)
    db.autocommit = True
    with db.cursor() as cur:  # mimic prod: everything owned by the bootstrap superuser
        cur.execute("CREATE TYPE mood AS ENUM ('a', 'b')")
        cur.execute("CREATE TABLE users (id serial PRIMARY KEY, m mood, name text)")
        cur.execute("CREATE TABLE alembic_version (version_num varchar(32))")
        cur.execute("CREATE SEQUENCE loose_seq")
        cur.execute("GRANT SELECT ON users TO PUBLIC")
    db.close()
    yield name
    with conn.cursor() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    conn.close()


def test_runbook_roles_ownership_and_privileges(scratch_db):
    res = _run_runbook(scratch_db)
    assert res.returncode == 0, res.stderr[-800:]
    assert _run_runbook(scratch_db).returncode == 0  # idempotent

    adm = _connect(scratch_db)
    adm.autocommit = True
    with adm.cursor() as cur:
        cur.execute("""SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls
                       FROM pg_roles WHERE rolname LIKE 'togi\\_%' AND rolname <> 'togi'""")
        roles = {r[0]: r[1:] for r in cur.fetchall()}
        assert set(roles) >= {"togi_owner", "togi_app", "togi_readonly"}
        for n in ("togi_owner", "togi_app", "togi_readonly"):
            assert roles[n] == (False,) * 5
        cur.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                       WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S')
                         AND pg_get_userbyid(c.relowner) <> 'togi_owner'""")
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT pg_get_userbyid(typowner) FROM pg_type WHERE typname = 'mood'")
        assert cur.fetchone()[0] == "togi_owner"
        cur.execute("SELECT has_table_privilege('public', 'users', 'SELECT'), "
                    "has_schema_privilege('public', 'public', 'CREATE')")
        assert cur.fetchone() == (False, False)
        cur.execute("SELECT setconfig FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole "
                    "WHERE r.rolname = 'togi_app'")
        cfg = cur.fetchone()[0]
        assert "statement_timeout=30s" in cfg
        assert "idle_in_transaction_session_timeout=5min" in cfg
    adm.close()

    app = _connect(scratch_db, "togi_app", PWS["app"])
    app.autocommit = True
    with app.cursor() as cur:
        cur.execute("INSERT INTO users (name) VALUES ('x')")
        cur.execute("SELECT nextval('users_id_seq')")
        cur.execute("SELECT count(*) FROM alembic_version")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("CREATE TABLE evil (a int)")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("DELETE FROM alembic_version")
        with pytest.raises(psycopg2.errors.InsufficientPrivilege):
            cur.execute("TRUNCATE users")
    app.close()

    owner = _connect(scratch_db, "togi_owner", PWS["owner"])  # a later migration
    owner.autocommit = True
    with owner.cursor() as cur:
        cur.execute("CREATE TABLE later (id serial PRIMARY KEY, v int)")
    owner.close()
    for user, pw, sql in (("togi_app", PWS["app"], "INSERT INTO later (v) VALUES (1)"),
                          ("togi_readonly", PWS["ro"], "SELECT * FROM later")):
        c = _connect(scratch_db, user, pw)
        c.autocommit = True
        with c.cursor() as cur:
            cur.execute(sql)  # default privileges cover new tables
        c.close()
    ro = _connect(scratch_db, "togi_readonly", PWS["ro"])
    ro.autocommit = True
    with ro.cursor() as cur, pytest.raises(psycopg2.errors.ReadOnlySqlTransaction):
        cur.execute("INSERT INTO later (v) VALUES (2)")
    ro.close()


def test_runbook_refuses_without_passwords(scratch_db):
    u = _url()
    res = subprocess.run(
        ["psql", "-X", "-q", "-h", u.hostname, "-p", str(u.port or 5432), "-U", u.username,
         "-d", scratch_db, "-v", "ON_ERROR_STOP=1"],
        input=SQL.read_text(), env={**os.environ, "PGPASSWORD": u.password or ""},
        capture_output=True, text=True, timeout=60,
    )
    assert "set owner_pw" in (res.stdout + res.stderr)
    with _connect(scratch_db) as c, c.cursor() as cur:
        cur.execute("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) = 'togi_owner'")
        assert cur.fetchone()[0] == 0  # nothing ran
