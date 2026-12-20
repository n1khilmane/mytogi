# 004. Backups go to DigitalOcean Spaces; droplet backups turned on

- **Status:** Accepted
- **Date:** 2026-11-01
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md) SEC-3 (#112)

## Context

SEC-3 needs an off-box target. DigitalOcean droplet backups are currently off.

## Decision

- Turn on DigitalOcean weekly droplet backups as the baseline.
- Daily `pg_dump -Fc`, encrypted with `age`, uploaded to a DigitalOcean Spaces bucket used only for backups. Use a write-only key and a lifecycle rule.

## Why

Spaces is with the same provider and billing as the droplet, and it is S3-compatible, so standard tooling works.

## Alternatives considered

- **AWS S3:** offers a stronger provider-separation story, but it adds a second cloud account to manage.

## Consequences

One provider holds both the primary and the backup data, so a DigitalOcean account compromise affects both. The `age` private key lives only in the password manager, so the backup objects alone are unreadable.
