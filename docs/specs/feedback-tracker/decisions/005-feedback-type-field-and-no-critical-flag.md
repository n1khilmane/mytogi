# 005. Feedback type field; no Critical flag

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

Jordan proposed a Type field and a Critical flag that users could set on edits and dismissals. Tickets already have Low, Medium and High priority. The first spec had only a Source field (From Togi or From team).

## Decision

- **Type** values: Dismissed, Missed, Edited (set automatically, always backend work), or UI and Backend (picked by the writer on manual tickets, required).
- **Intake channel** replaces Source: where the ticket came from (Gmail sidebar, web app, Canny import).
- **Togi inputs** is a separate automatic field: what Togi saw when it made the call (email subject today, Granola notes later).
- **No Critical flag.** Urgent issues get High priority on the dashboard.

## Why

- Tagging manual feedback UI or Backend lets a developer batch UI fixes together (Jordan's reason).
- Splitting "where it came from" from "what Togi saw" avoids two meanings for one word, Source.
- Critical and High priority would say the same thing, and a user-set Critical tends to be used for everything.

## Alternatives considered

- **Bug / AI quality / Feature request instead of UI / Backend:** proposed by Nikhil. Jordan preferred UI / Backend for batching; revisit if it doesn't help.
- **Keep the Critical flag:** duplicate of priority.

## Consequences

- `FeedbackType` gains `manual_ui` and `manual_backend`.
- The type filter replaces the source filter on the dashboard.
