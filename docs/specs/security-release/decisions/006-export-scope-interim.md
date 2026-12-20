# 006. Data export scope (interim)

- **Status:** Accepted as interim; to revisit with the founders
- **Date:** 2026-11-04
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md) SEC-5 (#114), PR #149

## Context

SEC-5 adds `GET /api/auth/me/export`. It returns the spec's list: profile (no credentials), commitments, tasks, contacts, contexts, drafts and follow-up drafts. Its docstring said "everything we hold", which is not true. Review on #149 asked whether to rename it or to widen it. A GDPR access request (art. 15) covers all personal data, including the email-derived content that the export leaves out.

## Decision

Keep the export to the account data above, and say so:
- The export JSON has a `notIncluded` list naming what is left out: `model_invocations` (AI prompts and responses), thread summaries, `emails_processed` and `meetings_processed` (incl. transcripts), feedback tickets, comments and `suggestion_feedback`, telemetry and UI events, initiatives and people entities, agent chat.
- Code and docs describe it as "account data", never "everything".
- A full access request is answered by hand: the founders run a SQL pull of those tables for the user id.

## Why

With 2 to 3 internal feedback users, a manual pull is cheap and rare. An export that claims to be complete but leaves out the email-derived content is worse than an honest partial one. This choice is reversible: widening later changes no stored data.

## Alternatives considered

- **Widen to every user-scoped table now:** generic over `userId` columns, like `delete_user_data`. About half a day. Exports get large (prompts), and retention (decision 001) is still open, so the size is unknown.
- **Middle ground:** add prompts, thread summaries and feedback; leave telemetry out.

## Consequences

Revisit before the first paying or EU enterprise customer, or when decision 001 is settled. Widening is the likely outcome: build it on the `delete_user_data` table walk (tests already find every user table) and drop `notIncluded`. The privacy policy (SEC-5 item 5) must describe the export as account data and say how to request the rest.
