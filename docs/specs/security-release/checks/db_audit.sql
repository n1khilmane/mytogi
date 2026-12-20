-- Read-only DB audit: system catalogs and aggregate counts only, no user rows.
-- Usage from a workstation, before SEC-7 (root SSH allowed):
--   ssh root@<droplet> "docker exec -i -e PGOPTIONS='-c default_transaction_read_only=on' togi-postgres sh -c 'psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -X'" < db_audit.sql
-- After SEC-7 (PermitRootLogin no): same command with `ssh <admin>@<droplet> "sudo docker exec -i ..."`.
\pset pager off
\echo === VERSION
SELECT version();
\echo === ROLES
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolcanlogin, rolreplication, rolbypassrls, rolvaliduntil
FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY 1;
\echo === PW_HASH_TYPE
SELECT usename, CASE WHEN passwd LIKE 'SCRAM%' THEN 'scram' WHEN passwd LIKE 'md5%' THEN 'md5' WHEN passwd IS NULL THEN 'none' ELSE 'other' END FROM pg_shadow;
\echo === HBA
SELECT type, database, user_name, address, auth_method FROM pg_hba_file_rules;
\echo === SETTINGS
SELECT name, setting FROM pg_settings WHERE name IN ('listen_addresses','ssl','password_encryption','log_connections','log_disconnections','log_statement','log_min_duration_statement','statement_timeout','idle_in_transaction_session_timeout','max_connections','shared_preload_libraries','archive_mode','wal_level');
\echo === SCHEMA_DB_ACL
SELECT nspname, nspacl FROM pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname <> 'information_schema';
SELECT datname, datacl, pg_size_pretty(pg_database_size(datname)) FROM pg_database WHERE datname NOT LIKE 'template%';
\echo === GRANTEES
SELECT grantee, count(DISTINCT table_name) AS tables, string_agg(DISTINCT privilege_type, ',') AS privs
FROM information_schema.role_table_grants WHERE table_schema='public' GROUP BY 1;
\echo === RLS_ENABLED_TABLES
SELECT count(*) FILTER (WHERE relrowsecurity) AS rls_on, count(*) AS total
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND relkind='r';
\echo === EXTENSIONS
SELECT extname, extversion FROM pg_extension;
\echo === SECDEF_FUNCS
SELECT n.nspname, p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog','information_schema');
\echo === CONNECTIONS
SELECT a.usename, a.client_addr, a.application_name, s.ssl, count(*) FROM pg_stat_activity a LEFT JOIN pg_stat_ssl s USING (pid) WHERE a.backend_type='client backend' GROUP BY 1,2,3,4;
\echo === TABLES_BY_SIZE
SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_stat_user_tables ORDER BY pg_total_relation_size(relid) DESC;
\echo === PLAINTEXT_CREDENTIALS
SELECT
 count(*) AS users,
 count(*) FILTER (WHERE "googleAccessToken"  IS NOT NULL AND "googleAccessToken"  NOT LIKE 'enc:v1:%') AS plain_access,
 count(*) FILTER (WHERE "googleRefreshToken" IS NOT NULL AND "googleRefreshToken" NOT LIKE 'enc:v1:%') AS plain_refresh,
 count(*) FILTER (WHERE "hubspotApiKey"      IS NOT NULL AND "hubspotApiKey"      NOT LIKE 'enc:v1:%') AS plain_hubspot
FROM users;
\echo === PASSWORD_HASH_ALGO
SELECT left("passwordHash", 4) AS algo, count(*) FROM users WHERE "passwordHash" IS NOT NULL GROUP BY 1;
\echo === SESSIONS
SELECT count(*) FILTER (WHERE "revokedAt" IS NULL AND "expiresAt" > now()) AS active,
       count(*) FILTER (WHERE "expiresAt" <= now()) AS expired,
       count(*) FILTER (WHERE "revokedAt" IS NOT NULL) AS revoked,
       min("createdAt")::date AS oldest
FROM auth_sessions;
\echo === PII_COLUMNS
SELECT table_name, string_agg(column_name, ',' ORDER BY column_name) FROM information_schema.columns
WHERE table_schema='public' AND column_name ~* '(email|body|content|phone|snippet|subject|prompt|response|raw|text|transcript)'
GROUP BY 1 ORDER BY 1;
\echo === OLDEST_ROWS_RETENTION
-- SEC-6: oldest row still holding content. After the purge job, each must be newer than its window.
SELECT 'emails_processed' t, min("processedAt")::date AS oldest FROM emails_processed
UNION ALL SELECT 'model_invocations.promptText', min("createdAt")::date FROM model_invocations WHERE "promptText" IS NOT NULL
UNION ALL SELECT 'model_invocations.responseText', min("createdAt")::date FROM model_invocations WHERE "responseText" IS NOT NULL
UNION ALL SELECT 'meetings_processed.transcript', min("processedAt")::date FROM meetings_processed WHERE transcript IS NOT NULL
UNION ALL SELECT 'followup_drafts', min("createdAt")::date FROM followup_drafts;
