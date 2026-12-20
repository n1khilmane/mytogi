# 004. Group duplicate implicit feedback into one ticket

- **Status:** Accepted
- **Date:** 2026-10-20
- **Decided by:** Jordan, Nikhil
- **Affects:** [Feedback tracker spec](../spec.md)

## Context

One detection bug can cause many corrections. If Togi keeps getting something wrong, 20 dismissals over a week would mean 20 tickets, each with its own 2-day limit, for one fix.

## Decision

- A new implicit case joins an open ticket with the same group key instead of opening a new ticket.
- Group key in this version: type plus dismiss reason (Dismissed), or type plus edited field (Edited).
- The ticket shows a case count and lists each case.
- Anyone can move a case to another ticket or split it out when the grouping is wrong.
- If the matching ticket is Done or Archived, a new case opens a new ticket linked to the old one.

## Why

- One problem, one decision, one fix.
- The case count shows how often a problem happens, which helps set priority.
- A simple key is enough now that edits only arrive when flagged ([003](003-only-flagged-edits-create-feedback.md)).

## Alternatives considered

- **One ticket per correction:** doesn't scale.
- **AI matching from day one (Jordan asked about this):** more build work and harder to trust at first. Planned for later: AI suggests a match and a person confirms.

## Consequences

- Data model: `groupId` self-FK from a case to its ticket; the board shows only tickets.
- Groups by reason are coarse; manual move and split are needed from the start.
- Open: how to group Missed commitments, which have no reason.
