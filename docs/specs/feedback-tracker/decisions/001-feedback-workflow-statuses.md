# 001. Feedback workflow: seven statuses, Discuss before work

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

The first draft had five statuses: To Do, In Progress, In Review, Done and No Action Needed. "In Review" had no clear meaning: it was described as triage, but sat after the work. There was also no place for "worth doing, not now", and no step for checking that a fix actually worked.

## Decision

Seven statuses:

- **Main path:** New → In Progress → Verifying → Done.
- **Discuss:** for tickets whose fix isn't straightforward. Raised at the next team meeting, which sends them to In Progress, Long Term or Archived.
- **Long Term:** parked. Later picked up (In Progress) or closed (Archived).
- **Archived:** closed without a fix. Replaces No Action Needed.
- Fixes the developer is certain about skip Verifying. Small, clear fixes skip Discuss.

## Why

- Jordan proposed Review as a meeting step before work. We renamed it Discuss so nobody reads it as "check the finished fix".
- Long Term gives the meeting a real outcome other than "do it now" or "close it".
- Verifying matters most for AI fixes, where a prompt change might not fix the case.

## Alternatives considered

- **Keep In Review after In Progress:** confused review-before-work with checking-after-work.
- **Every ticket through the meeting:** a one-line fix would wait a week.

## Consequences

- Existing `review` rows migrate to `verifying`; `discuss` and `long_term` are new values.
- The board shows five columns; Long Term and Archived sit behind a toggle.
