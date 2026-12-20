# 001: Phase 1 uses free tiers only

| | |
| --- | --- |
| Status | Accepted |
| Date | 2026-11-21 |
| Decided by | Nikhil |

## Decision

Phase 1 monitoring costs $0. It uses UptimeRobot, Healthchecks.io, DigitalOcean Monitoring and a GCP budget alert, plus our own email alerts through the existing SMTP mailer.

## Why

The rollout is 2–3 users. Free tiers cover every alert in the spec at this size. Paid tools can wait until we know what we are missing.

## Alternatives considered

- Sentry or Better Stack paid plans now. They add error grouping and log search, but cost money, and Sentry is blocked on SEC-22 scrubbing anyway.

## Cost

No error grouping or log search. Debugging still means `docker logs` on the droplet. Revisit in phase 2.
