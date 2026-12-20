# 009. Discuss has a 3-working-day limit; overdue moves need a reason

- **Status:** Accepted
- **Date:** 2026-10-22
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md). Supersedes the part of [001](001-feedback-workflow-statuses.md) where Discuss is "raised at the next meeting" and has no limit of its own.

## Context

Decision 001 sent tickets that need a decision to Discuss, to be raised at the next team meeting. That made Discuss a waiting room: an urgent question could sit for a week, and nothing showed it. Separately, when a ticket ran late we had no record of why, so we couldn't learn what causes delays.

## Decision

- **Discuss means "needs discussion", not "wait for the meeting".** Urgent ones are discussed async (Slack) right away.
- A Discuss ticket without a target date shows as overdue 3 working days after it entered Discuss (`FEEDBACK_DISCUSS_LIMIT_WORKDAYS`). With a target date, the target date applies, as for In Progress and Verifying.
- The clock starts when the ticket enters Discuss. Editing a field doesn't restart it.
- **Moving or re-dating an overdue ticket asks for a one-line reason.** The reason is kept in the activity log.

## Why

- A limit keeps Discuss honest without forcing a meeting for every question.
- Reasons for slips are cheap to collect at the moment of the move and show patterns later (blocked on design, underestimated, waiting on a founder).

## Alternatives considered

- **Keep Discuss meeting-only:** urgent decisions wait up to a week.
- **Require a target date on entering Discuss:** people would enter a made-up date to get past the prompt.
- **Reason as a required field on the ticket:** it would be overwritten by the next slip. The activity log keeps every one.

## Consequences

- `devStatusAt` is stamped only when a ticket enters a status, so later edits don't reset the Discuss clock.
- `PATCH /{id}/status` and `PATCH /{id}` accept `overdueReason`, logged as an `overdue_reason` event.
- The web app shows Discuss as "Needs a decision" with a 3-working-day hint, and asks for the reason whenever an overdue ticket is moved or re-dated.
