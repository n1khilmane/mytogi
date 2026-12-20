# 010. Feature filter and Area field

- **Status:** Proposed
- **Date:** 2026-11-11
- **Decided by:** (pending review)
- **Affects:** [Feedback tracker spec](../spec.md). Supersedes the spec line "There are no tags" and, in [005](005-feedback-type-field-and-no-critical-flag.md), the note that automatic types (Dismissed, Missed, Edited) are always backend work.

## Context

The queue could not be sorted by which part of Togi a ticket was about (commitment detection, completion detection, waiting-on detection, closure) or by where the fix lives. Every Togi-created row already records its feature in `pipeline`, set by the endpoint that wrote it, but the dashboard did not expose it. Where the fix lives is not knowable when the user gives feedback: a missed commitment can be a prompt problem, a backend bug or a sidebar bug.

## Decision

- **Feature** is a filter and a label, not a new field. It is read from `pipeline`: Commitment detection (`commitment_v1`), Completion detection (`completion_v1`), Waiting-on detection (`counterparty_v1`), Waiting-on closure (`closure_v1`), Manual (`manual`). The extension sends nothing new.
- **Area** is a new optional field set by the team at triage: UI, Backend or Detection. Empty means untagged, and the dashboard can filter to untagged tickets.
- Manual tickets get Area from their UI / Backend type at creation, and changing that type updates Area.

## Why

- `pipeline` is already set on every write path, so tagging in the extension would duplicate it and could drift.
- Only the developer looking at a ticket knows where the fix lives, so Area is set by the team. Users are not asked for it.
- A fixed list of three keeps filtering reliable. Free-form tags would split on spelling.

## Alternatives considered

- **A stored `feature` column, or tags hardcoded per extension step:** both repeat `pipeline`.
- **Free-form tags (many per ticket):** flexible, but filters break on variants. Revisit if the three areas are not enough.
- **The user picks the area in the extension:** extra friction for an answer the user cannot know.

## Consequences

- `suggestion_feedback.area` (String, nullable). Migration `20261111_feedback_area` backfills manual tickets.
- `GET /api/feedback/dashboard` takes `flow` = `commitments | completions | waiting_on | closure | manual` and `area` = `ui | backend | detection | none`. `waiting_on` now means counterparty detection only; closure has its own value.
- `PATCH /api/feedback/{id}` accepts `area`, and each change is written to the activity log.
