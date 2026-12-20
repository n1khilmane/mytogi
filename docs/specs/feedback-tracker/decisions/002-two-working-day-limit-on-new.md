# 002. 2-working-day limit on New feedback

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil, Anish
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

Jordan wanted a timer on New so that every ticket gets a decision quickly. The old dashboard used a 96-hour rule from creation, which counted weekends and applied to the whole fix, not the first decision.

## Decision

- A ticket may stay in New for at most 2 working days (Monday to Friday) from creation.
- Within that time it moves to In Progress or Discuss (or Archived, if it's a duplicate or not a problem).
- Nikhil and Anish move tickets out of New. Jordan and Maya file and comment but don't set fixes or timelines.
- This replaces the 96-hour rule. After New, the ticket's own target date, if set, decides overdue.
- Over the limit: the card turns red and counts in the summary. No Slack or email alerts in this version.

## Why

- A fast first decision matters more than a fast fix: it tells the reporter someone looked.
- Working days avoid tickets going red over a weekend.
- The developers decide fixes because they know what is practical; Jordan asked for this explicitly.

## Alternatives considered

- **Keep the 96-hour rule:** counted weekends and mixed "looked at" with "fixed".
- **Rotate the job across the whole team:** the founders aren't the right people to judge fixes.

## Consequences

- Nikhil or Anish need to check New at least every working day.
- Bulk imports (Canny) must not land in New, or they break the limit on day one.
