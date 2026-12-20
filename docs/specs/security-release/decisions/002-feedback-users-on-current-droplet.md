# 002. First feedback users stay on the current droplet

- **Status:** Accepted
- **Date:** 2026-11-01
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md) · Compliance #136

## Context

The only droplet runs `dev` and is used as prod. The spec asked whether customers get a separate production environment.

## Decision

The first 2 to 3 feedback users (internal, like Jordan and Maya) run on the current droplet. A separate production environment is revisited before onboarding external companies.

## Why

The current users are founders and close partners giving feedback. A second environment now would double the ops work while the P0 items are still open.

## Alternatives considered

- **New prod droplet now:** cleaner, but it delays the security work itself.

## Consequences

The P0 items (SEC-1, 2, 3, 5, 6) still apply to this droplet, because it holds real Gmail data. A merge to `dev` reaches these users directly only for the frontend: `frontend-ci.yml` rsyncs the dashboard on every push to `dev`. The backend, nginx and the extension reach them only after a manual step (`scripts/deploy.sh` on the droplet, a Chrome Web Store upload). So the manual merge rule (approval, green CI, resolved threads) matters most for frontend changes, and backend PRs must not depend on a frontend change shipping first.
