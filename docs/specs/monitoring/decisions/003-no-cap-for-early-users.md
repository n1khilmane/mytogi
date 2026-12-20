# 003: No per-user LLM cap for early users

| | |
| --- | --- |
| Status | Accepted |
| Date | 2026-11-21 |
| Decided by | Nikhil |

## Decision

Early users have no per-user token cap. We alert when a user's daily usage crosses a threshold, but we never block their processing. The per-user cap is built but ships switched off (`LLM_DAILY_TOKEN_CAP_PER_USER = 0`).

## Why

The early-user phase exists to get as much feedback as possible. A cap would silently stop Togi for the exact people testing it, and they would read that as Togi being broken.

## Alternatives considered

- A cap at about 5x baseline (the first draft). Rejected for early users for the reason above.
- No tracking at all. Rejected: we still need to see the spend per user for pricing.

## Cost

One heavy user or a bug can run up spend. Two things contain it: the per-user spend alert, and the GCP budget alert. A global circuit breaker that only catches bugs is still an open question in the spec.
