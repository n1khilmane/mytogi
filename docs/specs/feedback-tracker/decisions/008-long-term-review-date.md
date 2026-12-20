# 008. Long Term tickets carry a review date

- **Status:** Accepted
- **Date:** 2026-10-22
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md), [001](001-feedback-workflow-statuses.md) (Long Term had nothing filled on entry)

## Context

Decision 001 made Long Term the place for "worth doing, but not now". Nothing ever brought a ticket back out, so Long Term risked becoming a second Canny backlog that no one reads.

## Decision

- Moving a ticket to Long Term requires a review date. It defaults to one month out (`FEEDBACK_LONG_TERM_REVIEW_DAYS`, 30).
- Optionally, the ticket also records what would bring it back sooner: free text ("after the UI detail bar ships") or a linked ticket.
- On the review date, or when the linked ticket closes, the ticket shows as "Due for review". The summary counts it and the team raises it at the next meeting.
- Long Term tickets are still never overdue. "Due for review" is a separate signal.

## Why

- A parked ticket needs a date to come back on, or it is effectively archived.
- A trigger or a linked ticket catches the common case where the work is blocked on something else, not just "later".

## Alternatives considered

- **No review date:** Long Term stays a dead end.
- **Make Long Term overdue after a while:** mixes "late" with "parked on purpose", and would turn the board red for planned work.

## Consequences

- Columns `reviewOn`, `reviewTrigger` and `reviewAfterId` on `suggestion_feedback`, a `?review=due` dashboard filter and a `dueForReview` count.
- Canny posts imported into Long Term get a review date and a note to review them at the import meeting.
