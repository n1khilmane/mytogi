# Monitoring, alerts and LLM token usage

| | |
| --- | --- |
| Status | In review |
| Owner | Nikhil |
| Last updated | 2026-11-21 |
| Review copy | This PR (discussion with Anish) |
| Folder | [README](README.md) |

## Summary

We roll Togi out to 2–3 new users soon. Today nobody gets told when prod breaks, and we don't know what each user costs in Gemini tokens. This spec proposes a small, mostly free setup so that Nikhil and Anish both hear about outages, silent failures and runaway LLM spend. A runaway user also gets stopped by a hard cap. Phase 1 needs no paid tools and about 1–2 days of code.

LLM output quality (e.g. the 2026-12-01 gemini-2.5-flash swap) is a separate topic, covered in PR #187.

## What we have today (checked 2026-11-21 on `dev`)

| Area | State | Gap |
| --- | --- | --- |
| Logs | structlog with email masking, stays in Docker container logs on the droplet | No search, no retention, nobody reads them |
| Errors | Sentry deliberately off (SEC-22, `backend/app/main.py:47`) | Uncaught exceptions only reach container logs |
| Uptime | `/health` public via nginx; `/health/*` returns 404 externally; Docker healthchecks + `restart: unless-stopped` | Nothing outside the droplet checks it. Droplet or nginx down = silence |
| Celery | 15+ beat tasks (`backend/app/jobs/celery_app.py`) | No failure hook, no "beat stopped" detection |
| Google OAuth | On `invalid_grant`/revoked, `gmail.py:90` and `meetings.py:77` clear the user's tokens and log a warning | The user's sync silently stops; nobody is told |
| LLM tokens | Every Gemini call goes through `_generate()` in `backend/app/services/ai/gemini.py`, which already reads `usage_metadata`. Only detection, completion and the architecture classifier write `model_invocations` rows | 7 call sites record nothing (kit service, kit follow-up, role inference, counterparty ×2, description synthesizer, state extractor). No cost view, no cap |
| Spend | Google billing only | No budget alert |
| Backups | `scripts/backup.sh` + systemd timer | No alert if a backup stops running |

## What should alert

Both Nikhil and Anish get every alert. Alerts must never contain email bodies, subjects or addresses, only user IDs, counts and error class names.

| # | Event | Detected by | Severity |
| --- | --- | --- | --- |
| A1 | Site or API down (`https://app.togi.example/health` fails) | External uptime monitor | Page now |
| A2 | Celery worker or beat stopped (email scan hasn't completed in 15 min) | Dead-man heartbeat: `scan_emails` pings on success | Page now |
| A3 | A Celery task raised | `task_failure` signal handler, deduped to 1 alert per task per hour (Redis key) | Now |
| A4 | A user's Google token got revoked/expired | Hook at the two token-clearing spots | Now |
| A5 | A user had no successful scan in 24h, or 0 new commitments in 48h while emails were scanned | Daily check task | Daily digest |
| A6 | LLM spend: user over daily spend-alert level; total daily spend over threshold | Token ledger (below) | Now |
| A7 | Google billing budget 50/90/100% | GCP budget alert | Now (email) |
| A8 | Droplet disk >80%, memory >90%, CPU >90% for 10 min | DigitalOcean Monitoring alerts | Now (email) |
| A9 | Nightly backup didn't run | Dead-man heartbeat from `backup.sh` | Now |

Plus a **daily digest** (one message, every morning): per user, emails scanned, LLM calls, failures, tokens, estimated $, commitments created, last successful scan. With 2–3 users this digest is probably the single most useful thing. We read it every day and spot problems before users do.

## LLM token usage

### Ledger

- Record every call in `_generate()`, the one choke point, instead of at each call site. Add a lightweight `llm_usage` table: `userId`, `callSite`, `model`, `promptTokens`, `responseTokens`, `latencyMs`, `success`, `createdAt`. It stores no prompt or response text, so no PII and no retention problem.
- `_generate()` doesn't know the user or call site today. Pass them through a `contextvars` value set at the start of each per-user Celery task and route, plus a `call_site` argument on `_generate()`. A call with no context still gets logged, as `userId = NULL`, `callSite = "unknown"`. That way gaps show up in the digest.
- `model_invocations` stays as is (it holds full prompts for feedback replay). Replays (`run_type != production`) go to the ledger too, tagged, so we can see eval spend.
- Price table in config (`LLM_PRICES` per model, input/output per 1M tokens) for estimated $. Google billing remains the source of truth for the real bill.

### Caps

Early users get **no per-user cap** ([decision 003](decisions/003-no-cap-for-early-users.md)). We want as much feedback from them as possible, and a cap would silently stop Togi for exactly the people testing it. Instead:

- **Per-user spend alert, no block.** `_generate()` adds tokens to a Redis counter (`llm:tokens:<user>:<date>`). When a user crosses `LLM_DAILY_TOKEN_ALERT_PER_USER`, A6 fires once per user per day. Processing continues. Set the value after 1 week of baseline, at about 3x the heaviest user's normal day.
- **Per-user cap is built but off.** `LLM_DAILY_TOKEN_CAP_PER_USER = 0` means off. Turn it on when we leave the early-user phase or add self-serve signups. Over the cap, `_generate()` raises `LLMBudgetExceeded` and the scan leaves the email unprocessed so it retries the next day.
- **Global circuit breaker (proposed, to discuss).** `LLM_DAILY_TOKEN_CAP_GLOBAL`, set very high (about 10x the whole baseline). It exists only to catch bugs, such as a retry loop or a re-scan of every mailbox. Real usage from early users should never get near it. Off (`0`) until we have the baseline.
- GCP budget alert on the Gemini project (A7) is the last line. It covers the API key being used outside the app.

## Tools (phase 1, all free tier)

| Need | Tool | Cost |
| --- | --- | --- |
| Uptime (A1) | UptimeRobot (already suggested in `docs/MAINTENANCE.md`) or Better Stack | $0 |
| Dead-man heartbeats (A2, A9) | Healthchecks.io (20 checks free) | $0 |
| Droplet resources (A8) | DigitalOcean Monitoring | $0 |
| Billing (A7) | GCP budget alert | $0 |
| Alert delivery (A3–A6, digest) | Email through the existing SMTP mailer (`app/services/mailer.py`) to `ALERT_EMAILS` (Nikhil + Anish) | $0 |

Code side: one `app/services/alerts.py` with `notify(event, severity, **fields)`. It masks emails, dedupes through Redis, and sends with `mailer.send_email` from a Celery task (the mailer blocks). All the alerts above call it. The mailer sends nothing when `SMTP_HOST` is empty, so prod needs SMTP set up first. The external tools (UptimeRobot, Healthchecks.io, DO, GCP) send their own emails and don't depend on our SMTP.

**Alert hours** ([decision 002](decisions/002-email-weekday-alerts.md)): alerts are emailed as they happen, at any time. That costs nothing and leaves a record. We only respond on weekdays. Anything that fires on a weekend gets handled Monday, and the Monday digest lists the weekend's alerts.

## Phase 2 (after rollout, needs a budget decision)

- Error tracking: Sentry with the SEC-22 scrubbing (`send_default_pii=False`, `include_local_variables=False`, `before_send` masking) and a subprocessor-list update. Alternative: self-hosted GlitchTip (no new subprocessor, but we run it). Team plan ~$26/mo; free tier probably enough at this size.
- Log shipping/search (Better Stack Logs, Grafana Cloud free tier) if `docker logs` over SSH gets painful.
- Analytics-page tile for LLM cost per user, from `llm_usage`.

## Rollout order

1. **No code, Anish, today:** UptimeRobot on `/health`, DO Monitoring alerts, GCP budget alert, Healthchecks.io checks, and confirm SMTP works in prod.
2. **PR 1:** `alerts.py` + Celery `task_failure` hook + OAuth-revoked hook + Healthchecks pings (scan, backup).
3. **PR 2:** `llm_usage` ledger + context plumbing + daily digest (A5 included).
4. **PR 3 (after 1-week baseline):** per-user spend alert, plus the per-user cap and global circuit breaker shipped switched off.

## Not in this version

- LLM output quality monitoring (PR #187 / separate spec).
- On-call rotation, SMS/phone paging, status page.
- User-facing "reconnect Google" banner for A4 (product question; PR #183 touches reconnect).

## Open questions

- [ ] Global circuit breaker for early users: keep it (set very high, catches bugs only) or no limit at all?
- [ ] Global daily $ alert threshold for A6: $5? $20?
- [ ] When the early-user phase ends, what should the per-user cap be, and should users be told when they hit it?
- [ ] Is SMTP configured in prod (`SMTP_HOST`, `EMAIL_FROM`)? If not, which provider?
- [ ] Phase 2 error tracking: Sentry (with SEC-22 scrubbing) or GlitchTip?
