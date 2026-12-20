-- SEC-2 runbook: least-privilege database roles. Idempotent; safe to re-run.
--
-- Run as the bootstrap superuser (togi) against the app database, via scripts/db_roles.sh
-- (which feeds the passwords on stdin so they never appear in argv):
--   togi_owner     LOGIN, owns schema + objects, used ONLY for migrations (MIGRATION_DATABASE_URL)
--   togi_app       LOGIN, SELECT/INSERT/UPDATE/DELETE + sequence USAGE; no DDL; statement_timeout
--   togi_readonly  LOGIN, SELECT only, read-only transactions (backups, ad-hoc reads, agent)
--
-- Ownership is moved object by object, NOT with REASSIGN OWNED BY togi: togi is the bootstrap
-- superuser and owns system objects, so Postgres refuses that command.
--
-- Required psql variables: owner_pw, app_pw, ro_pw. Optional: superuser_pw (resets the
-- break-glass `togi` password as SCRAM), app_statement_timeout (default 30s).

\set ON_ERROR_STOP on

SELECT :{?owner_pw} AND :{?app_pw} AND :{?ro_pw} AS vars_ok \gset
\if :vars_ok
\else
  \echo 'ERROR: set owner_pw, app_pw and ro_pw (use scripts/db_roles.sh)'
  \quit
\endif
\if :{?app_statement_timeout}
\else
  \set app_statement_timeout 30s
\endif

-- Passwords travel in ALTER ROLE statements: keep them out of the server log (SEC-13 logs DDL)
-- and hash them as SCRAM regardless of the server default.
SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET password_encryption = 'scram-sha-256';

\echo === ROLES
SELECT format('CREATE ROLE %I LOGIN', r.rolname)
FROM (VALUES ('togi_owner'), ('togi_app'), ('togi_readonly')) AS r(rolname)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE pg_roles.rolname = r.rolname) \gexec

ALTER ROLE togi_owner    WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'owner_pw';
ALTER ROLE togi_app      WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'app_pw';
ALTER ROLE togi_readonly WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'ro_pw';

ALTER ROLE togi_app      SET statement_timeout = :'app_statement_timeout';
-- SEC-13: per role, not server-wide. Scans and the architecture worker can hold a transaction
-- open across a slow Gemini/Gmail call; 5min frees stuck sessions without killing those.
ALTER ROLE togi_app      SET idle_in_transaction_session_timeout = '5min';
ALTER ROLE togi_readonly SET default_transaction_read_only = on;

\if :{?superuser_pw}
  \echo === BREAK_GLASS: resetting togi password (scram)
  ALTER ROLE togi PASSWORD :'superuser_pw';
\endif

-- Passwords are no longer needed; do not leave them in the psql session.
\unset owner_pw
\unset app_pw
\unset ro_pw
\unset superuser_pw

-- Database access: nobody gets in by PUBLIC default.
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO togi_owner, togi_app, togi_readonly', current_database()) \gexec
SELECT format('GRANT TEMPORARY ON DATABASE %I TO togi_app', current_database()) \gexec

\echo === OWNERSHIP
-- Per-object ALTER ... OWNER TO, generated from the catalog. Skips: objects already owned by
-- togi_owner (idempotent), extension members, and sequences owned by a column (serial/identity;
-- ALTER TABLE ... OWNER already moved those, and identity sequences refuse a direct change).
DO $$
DECLARE
  r record;
BEGIN
  IF (SELECT pg_get_userbyid(nspowner) FROM pg_namespace WHERE nspname = 'public') <> 'togi_owner' THEN
    ALTER SCHEMA public OWNER TO togi_owner;
  END IF;

  FOR r IN
    SELECT c.oid::regclass AS name,
           CASE c.relkind WHEN 'r' THEN 'TABLE' WHEN 'p' THEN 'TABLE' WHEN 'v' THEN 'VIEW'
                          WHEN 'm' THEN 'MATERIALIZED VIEW' WHEN 'S' THEN 'SEQUENCE' END AS kind
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public'
      AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
      AND pg_get_userbyid(c.relowner) <> 'togi_owner'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d
                      WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid
                        AND d.deptype IN ('e', 'a', 'i'))
    ORDER BY (c.relkind = 'S'), c.relname
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO togi_owner', r.kind, r.name);
    RAISE NOTICE 'owner -> togi_owner: % %', r.kind, r.name;
  END LOOP;

  -- standalone enum / domain types
  FOR r IN
    SELECT t.oid::regtype AS name
    FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
    WHERE n.nspname = 'public' AND t.typtype IN ('e', 'd')
      AND pg_get_userbyid(t.typowner) <> 'togi_owner'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d
                      WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER TYPE %s OWNER TO togi_owner', r.name);
    RAISE NOTICE 'owner -> togi_owner: TYPE %', r.name;
  END LOOP;

  -- functions / procedures that are not extension members
  FOR r IN
    SELECT p.oid::regprocedure AS name,
           CASE p.prokind WHEN 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END AS kind
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname = 'public' AND p.prokind IN ('f', 'p')
      AND pg_get_userbyid(p.proowner) <> 'togi_owner'
      AND NOT EXISTS (SELECT 1 FROM pg_depend d
                      WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO togi_owner', r.kind, r.name);
    RAISE NOTICE 'owner -> togi_owner: % %', r.kind, r.name;
  END LOOP;
END
$$;

\echo === GRANTS
-- Strip PUBLIC (CREATE on the schema, and any table/sequence grants such as the two SELECTs).
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

-- Make the grants exact on re-run: start the two login roles from nothing.
REVOKE ALL ON ALL TABLES    IN SCHEMA public FROM togi_app, togi_readonly;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM togi_app, togi_readonly;
REVOKE CREATE ON SCHEMA public FROM togi_app, togi_readonly;

GRANT USAGE ON SCHEMA public TO togi_app, togi_readonly;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO togi_app;
GRANT USAGE, SELECT                  ON ALL SEQUENCES IN SCHEMA public TO togi_app;
GRANT SELECT ON ALL TABLES    IN SCHEMA public TO togi_readonly;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO togi_readonly;

-- alembic_version is owned by migrations: the app may only read it (entrypoint's `alembic upgrade head`).
REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM togi_app;

-- Tables/sequences created by FUTURE migrations (run as togi_owner) get the same grants.
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO togi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO togi_app;
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public
  GRANT SELECT ON TABLES TO togi_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public
  GRANT SELECT ON SEQUENCES TO togi_readonly;
-- and nothing for PUBLIC on objects togi_owner creates
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public REVOKE ALL ON TABLES FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public REVOKE ALL ON SEQUENCES FROM PUBLIC;

\echo === VERIFY
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, rolbypassrls
FROM pg_roles WHERE rolname IN ('togi', 'togi_owner', 'togi_app', 'togi_readonly') ORDER BY 1;
SELECT pg_get_userbyid(c.relowner) AS owner, c.relkind, count(*)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S') GROUP BY 1, 2 ORDER BY 1, 2;
SELECT has_schema_privilege('public', 'public', 'CREATE')      AS public_can_create,
       has_schema_privilege('togi_app', 'public', 'CREATE')   AS app_can_create,
       has_schema_privilege('togi_owner', 'public', 'CREATE') AS owner_can_create;
