# Monitoring

How Nikhil and Anish find out that prod is broken or that LLM spend is running away, and how a runaway user gets capped.

| | |
| --- | --- |
| Status | In review |
| Owner | Nikhil |
| Last updated | 2026-11-21 |
| Review copy | PR discussion with Anish |

## In this folder

- [`spec.md`](spec.md): current state, alert list, token ledger and caps, tools, rollout order, open questions (5).
- [`decisions/`](decisions/):

| # | Decision | Status | Date |
| --- | --- | --- | --- |
| [001](decisions/001-free-tier-phase-1.md) | Phase 1 uses free tiers only | Accepted | 2026-11-21 |
| [002](decisions/002-email-weekday-alerts.md) | Alerts by email; respond on weekdays | Accepted | 2026-11-21 |
| [003](decisions/003-no-cap-for-early-users.md) | No per-user LLM cap for early users | Accepted | 2026-11-21 |

## History

- 2026-11-21: first draft, before the 2–3 user rollout.
- 2026-11-21: Nikhil's answers recorded as decisions 001–003 (free tier, email + weekday response, no cap for early users).
