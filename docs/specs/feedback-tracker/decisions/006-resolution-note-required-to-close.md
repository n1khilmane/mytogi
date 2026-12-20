# 006. Resolution note required to close a ticket

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

Closed tickets said nothing about what changed. When a problem came back, nobody could tell what had been tried.

## Decision

- Moving a ticket to Done requires a note of what was done. Add a PR link where there is one.
- Moving a ticket to Archived requires a note of why it was closed without a fix.
- The app asks for the note when someone moves the ticket, by drag or from the panel.

## Why

- One line at close time costs little and saves a lot of digging later.
- Archived reasons show which feedback was noise, which helps tune detection.

## Alternatives considered

- **Optional note:** in practice it would stay empty.
- **Note on Done only (Jordan's first idea):** Archived tickets need a reason just as much.

## Consequences

- The status API rejects `done` and `archived` without `resolutionNote`.
- Known no-fix cases archived automatically get a fixed note.
