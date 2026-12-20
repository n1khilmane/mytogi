# 002: Alerts go by email; we respond on weekdays

| | |
| --- | --- |
| Status | Accepted |
| Date | 2026-11-21 |
| Decided by | Nikhil |

## Decision

Every alert is emailed to both Nikhil and Anish. There is no Slack channel. Alerts are sent whenever they happen, including weekends. We only commit to responding on weekdays, and the Monday digest lists the weekend's alerts.

## Why

Email needs no new tool, and every external service supports it. With 2–3 users, no one needs to be woken up at night or on a weekend. Sending weekend alerts anyway costs nothing, and it leaves a timeline for Monday.

## Alternatives considered

- Slack incoming webhook. It is faster to read, but it is one more tool to set up.
- Suppressing weekend alerts. Rejected: it hides when a weekend problem started and gains nothing.

## Cost

A weekend outage can last until Monday. Revisit once users depend on Togi daily or pay for it.
