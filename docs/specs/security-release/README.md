# Security release readiness

Everything that has to change before Togi is sold to companies and direct users, in terms of data security. It comes from a read-only audit of the production droplet, the live database (system catalogs and counts only) and the code, run on 2026-10-30.

| | |
| --- | --- |
| Status | Approved |
| Owner | Nikhil |
| Last updated | 2026-11-01 |
| Review copy | none: repo is master (working checklist ticked in PRs) |

## In this folder

- [`spec.md`](spec.md): the handoff. Findings, requirements, acceptance criteria and the order of work.
- [`checks/host_audit.sh`](checks/host_audit.sh): read-only host, Docker, nginx, Redis and env-file checks. Prints no secret values.
- [`checks/db_audit.sql`](checks/db_audit.sql): read-only database checks (roles, auth, grants, settings, plaintext credentials, PII columns).

- [`decisions/`](decisions/): founder decisions 001–006 (001 reopened, 006 interim).

## History

- 2026-10-30: first draft from the release audit.
- 2026-11-01: approved; founder decisions recorded; merged-PR state corrected; issues #110–#137 created.
- 2026-11-04: decision 001 (retention) reopened, history kept and purge off by default; decision 002 corrected (only the frontend auto-deploys); decision 006 (interim export scope) added.
