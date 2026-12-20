# 003. Only flagged edits create feedback

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

Until now every edit a user made to a suggested commitment went into the feedback system. For most edits there was nothing Togi could reasonably have done differently: the user knew something that wasn't in the email. Real model errors were buried in that noise.

## Decision

- An edit creates feedback only when the user flags it as "Togi should have known this".
- After any edit to a suggested commitment, a small icon fades in on the card. Tapping it is the flag.
- The icon appears after any edit, including a single field such as the owner.
- Every edit is still saved quietly with what changed. Unflagged edits never become tickets.

## Why

- The user is the only person who knows whether the information was in the email.
- Few answers is the goal: only the edits that point at a real Togi mistake.
- Saving all edits keeps free test data for the verification sandbox.

## Alternatives considered

- **Every edit becomes a ticket (old behaviour):** too much noise.
- **The team decides during review:** we don't know what the user knew.
- **Show the icon only after several edits (Jordan's first idea):** misses one-field errors like a wrong owner.

## Consequences

- The Chrome extension changes: the flag icon on edited cards, and `userFlagged` on the edit event.
- Edited ticket volume drops sharply; edit accuracy is no longer measured from ticket counts.
- Open: whether the icon also shows on web app cards, and how it looks.
