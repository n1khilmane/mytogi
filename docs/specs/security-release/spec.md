# Security release readiness: handoff

| | |
| --- | --- |
| Status | Approved |
| Owner | Nikhil |
| Last updated | 2026-11-01 |
| Review copy | none: repo is master (Approved 2026-11-01). This is a working checklist that implementers tick in their PRs. |
| Tracking | Security release milestone (original private repo): one issue per SEC id (#110–#131), compliance #132–#136, post-merge re-review #137 |
| Folder | [README](README.md) · [checks](checks/) |

## Summary

Togi reads customers' Gmail and Calendar, so a leak of our database or server is a leak of their email. A read-only audit on 2026-10-30 found that the production droplet is not ready for external customers:

- The credential-encryption and session work (#98–#106) is merged to `dev` and has been live on the droplet since 2026-10-30 (`595db92`), deployed without the fresh pre-deploy backup. Its fix commits were merged without a re-review (#137).
- OAuth tokens are stored in plaintext.
- The app connects to Postgres as a superuser.
- There are no working backups.
- There is no way to delete an account or expire email content.

This document lists every item, what "done" means for each, and the order to do them in. Several items are already covered by merged PRs; see the table below rather than redoing them.

## How to use this document

- Each requirement has an ID (SEC-n), a priority, its status (existing PR or "not started"), the evidence, what to build, and acceptance criteria.
- **P0** blocks onboarding any external company. **P1** is required before general availability. **P2** is hardening.
- Open one PR per requirement (or per tight group) off `dev`, and put the SEC id in the PR title and `Closes #<issue>` in the body. Tick the checkbox here in the same PR.
- Merge rule (manual, because branch protection needs GitHub Pro on this private repo): an approval from someone other than the author, green CI, and every review thread resolved.
- After each fix, run the scripts in [`checks/`](checks/) and confirm the acceptance criteria. Run the SQL with `PGOPTIONS='-c default_transaction_read_only=on'`; see the header of each script.
- Production data rules still apply: no writes to real users' rows, and no reading user content. Destructive experiments go on the local test DB.

## What is already in good shape

Do not spend time here unless a change touches it.

- **Network exposure:** the firewall denies by default. Postgres, the API port and Redis are not reachable from the internet; they are bound to loopback or the internal Docker network.
- **SSH and TLS:** SSH is key-only. TLS is 1.2/1.3 with modern ciphers, HSTS has preload, and `server_tokens` is off. Certificates auto-renew through `certbot.timer`.
- **Containers:** app containers run as the non-root `togi` user, unprivileged, with no Docker socket mount, memory limits and log rotation.
- **Endpoint exposure:** on prod, `/openapi.json` and `/docs` are not exposed, and `/health/detailed` returns booleans only.
- **Routes:** most API routes filter by `userId`. Socket.IO rooms are per user. The OAuth `state` is CSRF-safe. Passwords are bcrypt. Stack traces are shown only in development.

## Merged PRs that already cover part of this

| PR | Branch | Covers | Oct 30 review blockers | State |
| --- | --- | --- | --- | --- |
| #98 | `bugfix/identity-email-binding` | Identity bound to verified email; team gate by user id | `FEEDBACK_TEAM_USER_IDS` rollout; a squatter password account blocks the real owner's Google sign-in | Merged 2026-10-30; fix re-reviewed 2026-11-01, follow-ups in #137 |
| #99 | `bugfix/oauth-state-and-token-delivery` | OAuth state bound to the browser; token in URL fragment | none recorded | Merged 2026-10-30 |
| #104 | `feature/token-encryption-at-rest` | SEC-1 code | Deploy ordering: the migration ran before the containers were recreated, so old code refreshed with ciphertext and wiped tokens; one bad ciphertext broke that user's scans | Merged 2026-10-30; fix re-reviewed 2026-11-01, follow-ups in #137 |
| #105 | `feature/revocable-sessions` | Short access tokens, revocable sessions, logout everywhere | HIGH: interceptor skips refresh for `/api/auth/me` (logout after 15 minutes idle); non-atomic rotation (multi-tab logout); socket refresh never fires; logout fails with an expired token; refresh limit per IP | Merged 2026-10-30; fix re-reviewed 2026-11-01, follow-ups in #137 |
| #106 | `feature/extension-google-signin` | Extension sign-in without pasted tokens | Manifest version not bumped; `clearToken` on any 401; popup refresh outside the service worker | Merged 2026-10-30; fix re-reviewed 2026-11-01, follow-ups in #137 |
| #97 | `bugfix/agent-tenant-scoping` | SEC-4 | none recorded | Merged 2026-10-30 |
| #101 | `bugfix/edge-xff-and-login-limit` | SEC-10 (X-Forwarded-For, login limit, exact `/health`) | none recorded | Merged 2026-10-30 |
| #102 | `bugfix/fk-ownership-checks` | SEC-17 (foreign key ownership) | none recorded | Merged 2026-10-30 |
| #100 | `bugfix/agent-chat-output` | Part of SEC-14 (CSP `img-src`) | none recorded | Merged 2026-10-30 |
| #103 | `bugfix/agent-approval-binding` | Agent executes only the approved action | A stale action was marked as executed | Merged 2026-10-30; fix re-reviewed 2026-11-01, follow-ups in #137 |

All ten PRs merged on 2026-10-30. The fix commits on #98, #103, #104, #105 and #106 were merged without a re-review. The post-merge re-review (2026-11-01) found four medium issues and seven low ones; they are listed in #137 and need `bugfix/` PRs before the SEC-1 deploy. `dev` CI was red after these merges (unpinned bcrypt broke 27 auth tests); #109 fixes it.

The #98 → #106 stack is deployed (2026-10-30). Verified 2026-11-02: 0 plaintext / 3 encrypted refresh tokens, sessions in use, scans running, no decrypt or `invalid_grant` errors. It still needs the holistic droplet test, and the founders' Google reconnect.

---

## P0: release blockers

### SEC-1: Encrypt OAuth credentials at rest in production
- [ ] Done
- **Status:** code in #104. Not deployed.
- **Blocker on #104, which must be resolved before this step:**
  - Deploy ordering: an earlier version encrypted tokens in an alembic migration. `deploy.sh` runs migrations before recreating containers, so the old code would refresh with ciphertext, get `invalid_grant` and null the tokens.
  - One bad ciphertext broke scans for that user.
  - Both are addressed in `88b0a20`, which drops the migration, runs `backend/scripts/encrypt_credentials.py` from `deploy.sh` after the new containers are up, and reads an undecryptable value as "not connected". The reviewer still has to confirm the fix.
- **Evidence:** in prod `users`, 3 Google access tokens, 3 Google refresh tokens and 1 HubSpot key are stored without the `enc:v1:` prefix. `TOKEN_ENCRYPTION_KEY` is not set in `.env.prod` or in any container. Prod (`dev` @ 02f15eb) has no `app/crypto.py` and no `auth_sessions` table.
- **Requirements:**
  1. Merge the #98 to #106 stack after its review threads are resolved (see the table above).
  2. Generate a Fernet key (`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) and set it in `.env.prod` as `TOKEN_ENCRYPTION_KEY`. Keep a copy in the team password manager. Losing it forces every user to reconnect Google.
  3. Do not add new wiring for the key; #104 already covers it. The api and celery services get it through `env_file: .env.prod`, `deploy.sh` refuses an empty or placeholder key, and both backend and agent validate it at startup. Only verify that the agent service gets it too when it is added to prod compose.
  4. **Immediately before deploying**, take a fresh `pg_dump -Fc` (see "Suggested order" step 0) and copy it off the droplet. The newest dump is from Oct 24.
  5. Build and deploy. `deploy.sh` runs `encrypt_credentials.py` after the containers are up. Check its output for rows that failed.
  6. Have the founders disconnect and reconnect Google. Old plaintext tokens exist in the backup files (SEC-3), so they must be rotated.
- **Acceptance:**
  - The `PLAINTEXT_CREDENTIALS` query in `db_audit.sql` returns 0 / 0 / 0.
  - The app refuses to start when `TOKEN_ENCRYPTION_KEY` is missing.
  - `auth_sessions` exists and has active rows.

### SEC-2: Least-privilege database roles and password auth
- [ ] Done
- **Status:** not started.
- **Evidence:**
  - The only role is `togi`: superuser, createrole, createdb, replication and bypassrls. The app, workers and migrations all use it.
  - `pg_hba` uses `trust` for `local`, `127.0.0.1` and `::1`.
  - `PUBLIC` has `CREATE` on schema `public`, and two tables grant `SELECT` to `PUBLIC`.
- **Impact:** any SQL injection or app compromise gets full database control (DDL, `COPY ... PROGRAM`, role creation). Any process on the host can log in without a password through the loopback port.
- **Requirements:**
  1. Alembic migration (or a one-off SQL runbook kept in `scripts/`) that creates:
     - `togi_owner` (LOGIN, used only through `MIGRATION_DATABASE_URL`): owns the schema and tables.
     - `togi_app` (LOGIN): `USAGE` on schema, `SELECT, INSERT, UPDATE, DELETE` on all tables, `USAGE, SELECT` on sequences. `ALTER DEFAULT PRIVILEGES` so that new tables are covered.
     - `togi_readonly` (LOGIN): `SELECT` only. Used by the agent and by ad-hoc reads.
  2. Transfer ownership of every existing object to `togi_owner`. Today they are all owned by `togi`, so the grants and `ALTER DEFAULT PRIVILEGES` would not cover them.
     - Use per-object `ALTER SCHEMA public OWNER TO togi_owner` and `ALTER TABLE / SEQUENCE / VIEW ... OWNER TO togi_owner`, generated with a `DO` block over `pg_class` in schema `public`, plus the `alembic_version` table.
     - Do **not** use `REASSIGN OWNED BY togi`. `togi` is the bootstrap superuser, so Postgres refuses that command because the role owns system objects.
     - Run `ALTER DEFAULT PRIVILEGES FOR ROLE togi_owner IN SCHEMA public GRANT ... TO togi_app` (and `SELECT` to `togi_readonly`) so tables created by future migrations are covered.
  3. `REVOKE CREATE ON SCHEMA public FROM PUBLIC`, and revoke the two `PUBLIC` table grants.
  4. Point `DATABASE_URL` for api and workers at `togi_app`. Run `alembic upgrade` (in `deploy.sh` and in `docker-entrypoint.sh`) as `togi_owner` through a separate `MIGRATION_DATABASE_URL`.
  5. Change the `trust` lines in `pg_hba.conf` to `scram-sha-256`.
     - Mount a custom `pg_hba.conf` into the container, or edit the one in the existing data volume, then run `SELECT pg_reload_conf()`. No restart is needed.
     - **Do not** use `POSTGRES_HOST_AUTH_METHOD`. It only applies on initdb into an empty data directory, so it does nothing on the existing volume. "Recreating" the volume to make it apply deletes the database.
     - Before reloading, confirm that the healthcheck (`pg_isready`) and the backup script still authenticate under the new rules.
  6. Keep the superuser for break-glass only, with its password in the password manager.
- **Acceptance:**
  - `ROLES` shows `togi_app` with every `rol*` flag false except `rolcanlogin`.
  - `HBA` shows no `trust` rows.
  - `CONNECTIONS` shows only `togi_app` (and `togi_readonly` for the agent).
  - A `CREATE TABLE` attempted as `togi_app` fails.
  - The full test suite passes when run with the app role.

### SEC-3: Automated, encrypted, off-box backups with a tested restore
- [ ] Done
- **Status:** not started.
- **Evidence:**
  - `scripts/backup.sh` exists but no cron job or timer runs it.
  - `/opt/togi/togi/backups` holds about 310 MB of manual dumps, the latest from Oct 24. They are unencrypted, on the same disk as the database, and contain the plaintext tokens from SEC-1.
  - `archive_mode` is off. DigitalOcean droplet backups cannot be confirmed from inside the droplet; check the console.
- **Requirements:**
  1. Turn on DigitalOcean weekly droplet backups as a baseline.
  2. Daily `pg_dump -Fc` run by a systemd timer. Encrypt each dump with `age` (public key on the box, private key only in the password manager) and upload it to DigitalOcean Spaces or S3 in a bucket used only for backups, with a write-only key and a lifecycle rule (for example 30 daily and 12 monthly).
  3. Write a restore runbook in `scripts/` and run it once against a scratch droplet or the local test DB. Record the date and duration in this spec.
  4. After SEC-1 is deployed and tokens are rotated, delete the old plaintext dumps in `/opt/togi/togi/backups`.
  5. Alert on backup failure, through Sentry or an email from the timer.
- **Acceptance:** a backup newer than 26 hours exists off-box and is encrypted. The restore was tested and documented. There are no plaintext `.sql`/`.sql.gz` files on the droplet.

### SEC-4: Agent reads scoped to the requesting user
- [ ] Done
- **Status:** #97. The agent is not in prod compose today, so this is not live yet. It blocks shipping the agent.
- **Evidence:** `togi-agent/app/services/togi_client.py`:
  - `get_deal_context` (`WHERE "dealId" = :deal_id`), `search_contacts` (ILIKE on name/email/company) and `get_thread_summary` (`WHERE "threadId" = :thread_id`) have no `userId` filter.
  - The subject-based `thread_summaries` enrichment has none either.
- **Impact:** one tenant, or a prompt-injection line in an incoming email, can read another company's contacts, deal snapshots and thread summaries.
- **Requirements:**
  - Every raw query in the agent filters on `"userId" = :user_id`, taking the id from the authenticated session and never from LLM tool arguments.
  - The agent connects as `togi_readonly` (SEC-2).
  - Add a test that seeds two users and asserts that user A's tools cannot return user B's rows, for every tool.
- **Acceptance:** `rg 'FROM (deal_contexts|contacts|thread_summaries)' togi-agent` shows a `userId` filter on every hit. The two-user test passes.

### SEC-5: Account deletion, data export, Google disconnect
- [ ] Done
- **Status:** not started. #105 adds session revoke and logout only.
- **Evidence:** there is no delete-account or export endpoint. Google tokens are cleared only on `invalid_grant` (`services/gmail/gmail.py`, `services/meetings/meetings.py`). Nothing calls Google's revoke endpoint.
- **Impact:** we can't honour a GDPR/CCPA erasure request. This breaks the Google API Services User Data Policy, blocks Google verification, and fails enterprise security questionnaires.
- **Requirements:**
  1. `DELETE /api/auth/me` (re-auth or confirm phrase required). It:
     - POSTs the refresh token to `https://oauth2.googleapis.com/revoke`;
     - deletes the user and all their rows. Audit every foreign key to `users.id`, and any table holding user data without a foreign key (for example `model_invocations`, `suggestion_feedback`, `commitment_event_log`, `architecture_*`, `person_entities`). Add `ondelete="CASCADE"` or explicit deletes;
     - revokes all sessions;
     - logs an audit event without PII.
  2. `GET /api/auth/me/export`: JSON of the user's profile, commitments, tasks, contacts, contexts and drafts.
  3. `POST /api/integrations/google/disconnect`: revoke at Google, null the tokens, stop scans for that user.
  4. Dashboard settings buttons for all three. The extension shows a signed-out state after deletion.
  5. Update the privacy policy page to describe deletion and export.
- **Acceptance:** an integration test creates a user with rows in every user-scoped table, calls delete, and asserts zero rows remain for that user id in all tables. The Google revoke call is mocked and asserted.

### SEC-6: Retention limits for email-derived content
- [ ] Done
- **Status:** not started.
- **Evidence:**
  - `model_invocations` holds 13.6k rows (120 MB) with full `promptText`/`responseText`, including email bodies.
  - `commitments.sourceText`, `thread_summaries`, `followup_drafts.body`, `meetings_processed.transcript` and `suggestion_feedback.body` also persist.
  - The oldest `emails_processed` row is from 2026-03-06. There is no purge job.
  - Agent chat messages are also kept in the extension's `chrome.storage.local`.
- **Requirements:**
  1. A Celery beat task `purge_expired_content`, running daily, with each window set by its own config value. Proposed defaults, to be confirmed in Open questions:
     - `model_invocations.promptText` and `responseText`: null after 30 days (keep the metadata row).
     - `meetings_processed.transcript`: null after 7 days.
     - `followup_drafts` that were rejected or sent: delete after 30 days.
     - Agent chat messages: 30 days.
  2. Prompt capture for training or replay (`feedback` join) is opt-in per user, and off by default for customer orgs.
  3. The extension stops persisting chat history in `chrome.storage.local`, or caps it at 30 days.
  4. The retention table is written into the privacy policy.
- **Acceptance:** after the task runs on a seeded test DB, no expired content remains. The task appears in the beat schedule. A test covers each table.

---

## P1: before general availability

### SEC-7: Host patching and SSH hardening
- [ ] Done
- **Status:** not started.
- **Evidence:**
  - 34 packages are pending and `reboot-required` is set (uptime is 10 weeks, so kernel fixes are not active).
  - `PermitRootLogin yes`, `X11Forwarding yes`.
  - 5,569 failed SSH attempts in 7 days, and fail2ban is not installed.
  - The GitHub Actions deploy key logs in as root.
  - The `togi` user is in `sudo` and `docker`.
- **Requirements:**
  1. Apply updates and reboot in a maintenance window. Unattended-upgrades is on; add automatic reboots at a quiet hour, or a monthly manual reboot.
  2. Install and enable fail2ban (sshd jail).
  3. `PermitRootLogin prohibit-password` now. Then create a `deploy` user for CI that can only write to `/opt/togi/togi/dist` (rsync `--rsync-path` restriction, or a `command=` restriction in `authorized_keys`), move the GitHub secret to it, and set `PermitRootLogin no`.
  4. Set `X11Forwarding no`.
  5. Add a DigitalOcean Cloud Firewall that limits port 22 to team IPs or Tailscale, with 80/443 open.
- **Acceptance:** `host_audit.sh` shows 0 pending security updates and no reboot-required, `permitrootlogin no` (or `prohibit-password` during the transition), fail2ban active, and `x11forwarding no`.

### SEC-8: Secret file permissions and stale copies
- [ ] Done
- **Status:** not started.
- **Evidence:** `.env.prod` is mode 664 (group `docker`, world-readable). `.env.prod.bak-sslip` is an untracked stale copy containing secrets, mode 644. The repo directory is 775.
- **Requirements:**
  - `chmod 600` on `.env.prod` and `.env`.
  - Delete `.env.prod.bak-sslip`.
  - `chmod 751` on `/opt/togi/togi` (not 750: the SEC-7 `deploy` user is in neither group and must traverse into `dist/`).
  - Have `deploy.sh` check the permissions on `.env.prod` and refuse to deploy if it is group- or world-readable.
- **Acceptance:** `ENV_FILES` in `host_audit.sh` shows `-rw-------` and no `.bak` files.

### SEC-9: Redis authentication
- [ ] Done
- **Status:** not started.
- **Evidence:** `requirepass` is empty, `protected-mode no`, `bind *`. Redis is not published on the host, but every container on the network can read and write the Celery queues, cache and rate-limit state.
- **Requirements:** start Redis with `--requirepass ${REDIS_PASSWORD}` (or an ACL user), and add the password to `REDIS_URL`, `RATE_LIMIT_STORAGE_URL` and the Celery broker/backend URLs in `.env.prod` and `.env.prod.example`.
- **Acceptance:** `redis-cli PING` without auth returns `NOAUTH`. All services are healthy.

### SEC-10: Client IP trust and auth rate limits
- [ ] Done
- **Status:** #101 (overwrites X-Forwarded-For, applies login limit, exact `/health`). The password and registration parts are not started.
- **Evidence:**
  - Prod compose sets `FORWARDED_ALLOW_IPS=*`, and nginx appends to the client-supplied `X-Forwarded-For`, so rate limits can be bypassed by spoofing it.
  - `login_limit` is defined in nginx but never used.
  - Registration is open, the password minimum is 6 (`schemas/api.py`), "User already exists" allows email enumeration, and there is no email verification.
- **Requirements:**
  1. Merge #101.
  2. Set the password minimum to 10 or more and block the top common passwords.
  3. Login and register return generic errors, with no difference between "exists" and "wrong password".
  4. Verify email before a password account can log in (or drop password registration if Google sign-in is the only path for customers).
- **Acceptance:** there are two layers, and each is tested separately.
  - **nginx (#101):** `login_limit` is `5r/m` with `burst=5 nodelay`. A burst of more than 10 login requests within a few seconds from one IP gets 429 for some of them.
  - **App (slowapi):** `AUTH_LIMIT = "10/15minutes"` in `app/ratelimit.py`. The 11th login attempt within 15 minutes from one IP gets 429, also when each request sends a different spoofed `X-Forwarded-For`. That spoofing case is what the #101 header fix makes true.
  - A test covers the password policy.

### SEC-11: Internal access to customer content
- [ ] Done
- **Status:** not started. #98 changes the team gate to user ids.
- **Evidence:** `routes/feedback.py` `/dashboard`, `/replay` and `/attachments` show every user's prompts, email subjects and edits to the feedback team.
- **Requirements:**
  - Customer-org users are excluded from the dashboard and replay by default, unless that user opted in (ties to SEC-6 item 2).
  - Redact email addresses and bodies in list views, and show them only on an explicit open, which is logged.
  - Add an access log table (`who`, `whose data`, `when`, `endpoint`).
  - Disclose internal access in the privacy policy and the Google Limited Use statement.
- **Acceptance:** a team member opening a customer item writes an access log row. Non-opted-in customer users do not appear.

### SEC-12: Dependency vulnerabilities
- [ ] Done
- **Status:** not started.
- **Evidence:**
  - `npm audit` (prod deps) reports 15 high and 3 moderate, including react-router/@remix-run/router, axios, ws, socket.io-parser and lodash.
  - Python: `python-jose==3.3.0` (CVE-2024-33663/33664), `python-multipart==0.0.6` (CVE-2024-24762), old celery/redis/python-socketio pins.
  - The agent has old FastAPI/uvicorn and unpinned `langchain*`.
  - `pip-audit` was not run.
- **Requirements:**
  - `npm audit fix` in the root, dashboard and extension.
  - Replace `python-jose` with `PyJWT` in the backend and agent.
  - Bump `python-multipart` and the other stale pins, and pin the langchain packages.
  - Add `pip-audit` and `npm audit --omit=dev --audit-level=high` to CI as blocking steps, and enable Dependabot.
- **Acceptance:** CI audit steps are green, and no high or critical findings remain.

### SEC-13: Database logging and timeouts
- [ ] Done
- **Status:** not started.
- **Evidence:** `log_connections`, `log_disconnections` and `log_statement` are off. `idle_in_transaction_session_timeout` and `statement_timeout` are 0. Server logs are only on the box; journald uses 3.9 GB with no cap.
- **Requirements:**
  - Postgres `command:` flags: `log_connections=on`, `log_disconnections=on`, `log_statement=ddl`; role-level `statement_timeout` (30s) and `idle_in_transaction_session_timeout` (5min) for `togi_app` only, set in `scripts/db_roles.sql`. Not server-wide: request and scan paths hold a transaction open across Gemini/Gmail calls, and owner migrations must not be cut off.
  - Ship container and auth logs off-box (DigitalOcean monitoring, Better Stack, or Sentry for errors at minimum).
  - Cap journald with `SystemMaxUse=500M`.
- **Acceptance:** the `SETTINGS` query shows the new values, and logs are visible off-box.

### SEC-14: Content Security Policy
- [ ] Done
- **Status:** #100 tightens `img-src` only.
- **Evidence:** CSP has `script-src 'unsafe-inline' 'unsafe-eval'` and `connect-src https: wss:`. The web access JWT lives in `localStorage`, so any XSS can steal it. The nested `location = /index.html` re-declares `add_header`, which drops the server-level security headers on the HTML document.
- **Requirements:**
  - Remove `unsafe-eval`, and replace `unsafe-inline` with hashes for the inline scripts Vite emits.
  - Restrict `connect-src` to `'self'` plus the Google endpoints we actually call.
  - Repeat the security headers inside `location = /index.html`.
  - Optional: keep the web access token in memory only (the refresh cookie from #105 already makes this possible).
- **Acceptance:** `curl -sI https://<app-domain>/` shows CSP and HSTS on `/`. The app works with the new CSP: no console CSP violations on login, dashboard and chat.

---

## P2: hardening

- [ ] **SEC-15**: Fail startup in production when `JWT_SECRET` is shorter than 32 characters or matches a known placeholder (`config.py`).
- [ ] **SEC-16**: Socket.IO re-checks the session periodically and disconnects on logout or revoke. Log the user id instead of the email on connect and disconnect (`realtime.py`).
- [ ] **SEC-17**: Ownership checks on body-supplied foreign keys (`create_task.parentId`, `contexts.accountId`/`parentContextId`). Covered by #102.
- [ ] **SEC-18**: Refresh-token reuse detection: a replayed old refresh token revokes the whole session family (`sessions.py`, after #105).
- [ ] **SEC-19**: The extension service worker `FETCH`/`FETCH_STREAM` proxy accepts only URLs starting with `getApiUrl()`, and checks `sender.id`.
- [ ] **SEC-20**: Remove the stale UFW rule for `3001/tcp` and the stale `sslip.io` certificate. Stop tracking the root `.env` in git.
- [ ] **SEC-21**: The scan worker logged email addresses (3 lines in 24 hours). Log ids only, and add a structlog processor that masks email patterns.
- [ ] **SEC-22**: Sentry PII scrubbing. `SENTRY_DSN` is set in `.env.prod`, but no code calls `sentry_sdk.init` on `dev` (backend, agent or dashboard), so no events are sent today. Before anyone wires Sentry up:
  - `send_default_pii=False`;
  - a `before_send` that drops request bodies and masks email patterns in messages, extras and breadcrumbs;
  - `include_local_variables=False`, because local variables in stack frames can hold email bodies.

  Then add Sentry to the subprocessor list. Either wire it this way or remove `SENTRY_DSN` from `.env.prod`.

## Not code: compliance and process

These are owned by the founders, but block selling to companies.

- [ ] **Google OAuth verification:** `gmail.readonly` and `gmail.compose` are restricted scopes, so a CASA Tier 2 security assessment is needed before going past 100 users. SEC-1, 3, 5, 6, 11 and 13 map directly onto its questionnaire.
- [ ] **Gemini terms:** confirm the paid/Vertex terms exclude training on our data, sign the DPA, and list Gemini as a subprocessor.
- [ ] **Customer-facing documents:** privacy policy, subprocessor list (DigitalOcean, Google, Sentry), DPA template, and a security overview page for customer questionnaires.
- [ ] **Incident response runbook:** who rotates which secret (`JWT_SECRET`, `TOKEN_ENCRYPTION_KEY`, DB, Redis, Google client secret), and how users are notified.
- [ ] **Separate production environment:** today the only droplet runs the `dev` branch and is used as prod. Customers need a prod environment deployed from a release branch or tag, with its own secrets and DB.

## Suggested order

0. **Before any deploy in this list:** take a fresh `pg_dump -Fc` and copy it off the droplet. This doesn't wait for the full SEC-3 work, and it is mandatory right before the SEC-1 deploy, because `encrypt_credentials.py` rewrites every token.
1. **CI and re-review:** merge #109 (CI green) and the #137 follow-up PRs.
2. **SEC-1 (deployed 2026-10-30):** confirm the key is in the password manager, rotate the founders' Google tokens, and delete the pre-SEC-1 plaintext dumps once SEC-3 backups work.
3. **SEC-3:** backups. This is first among the not-started items, because SEC-2 changes the DB.
4. **SEC-2:** DB roles and `pg_hba`.
5. **SEC-7, SEC-8, SEC-9:** host, files, Redis. SEC-8 goes first (minutes of work); the rest can run in parallel with item 4.
6. **SEC-5 and SEC-6:** user data rights and retention.
7. **SEC-10 to SEC-14:** the parts not covered by the merged PRs.
8. **SEC-4:** verify #97 before the agent ships.
9. **P2.**

After the whole set is deployed, re-run both scripts in `checks/` and attach the output to the final PR.

## Decisions

Founder decisions from 2026-11-01 and later. They replace the open questions in the first draft.

- [001](decisions/001-retention-windows.md): retention windows for SEC-6. **Reopened 2026-11-04, pending discussion:** keep all history for now; the purge ships off by default.
- [002](decisions/002-feedback-users-on-current-droplet.md): the first feedback users stay on the current droplet.
- [003](decisions/003-keep-password-signup.md): password sign-up stays, so SEC-10 items 2 to 4 are in scope.
- [004](decisions/004-backups-to-digitalocean-spaces.md): backups go to DigitalOcean Spaces, and droplet backups are turned on (they are currently off).
- [005](decisions/005-repo-is-master.md): the repo is the master copy of this spec.
- [006](decisions/006-export-scope-interim.md): interim export scope: account data only, with a `notIncluded` list; to revisit.
- CASA and the other compliance items: Nikhil owns them, starting now (#132–#135).
