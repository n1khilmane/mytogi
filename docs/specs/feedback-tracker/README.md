# Feedback tracker

One tracker in the togi web app for all feedback: corrections users make to Togi, and bugs and ideas the team files by hand. Replaces Canny and the old filter-heavy feedback dashboard.

| | |
| --- | --- |
| Status | In review |
| Owner | Nikhil |
| Last updated | 2026-10-20 |
| Review copy | [Claude Docs](https://claude.ai/artifact/PFwZyzW1eqYPuQoALazgs3) (master until approved) |
| Prototype | [Clickable prototype](https://claude.ai/artifact/TGXgRLvsuo84RF7NzxX67W) (sample data) |

## Related

- [`../../FEEDBACK_SYSTEM.md`](../../FEEDBACK_SYSTEM.md): how feedback is captured and used for prompt refinement.
- Implementation: PRs #77–#82, #84, #85 and review fixes #86 (stacked on `dev`).

## In this folder

- [`spec.md`](spec.md): the full spec. Workflow, intake, fields, screens, dates, verification, Canny retirement, tech notes, open questions.
- [`diagrams/workflow.md`](diagrams/workflow.md): the seven-status workflow.
- [`decisions/`](decisions/):

| # | Decision | Status | Date |
| --- | --- | --- | --- |
| [001](decisions/001-feedback-workflow-statuses.md) | Seven statuses, Discuss before work | Accepted | 2026-10-20 |
| [002](decisions/002-two-working-day-limit-on-new.md) | 2-working-day limit on New | Accepted | 2026-10-20 |
| [003](decisions/003-only-flagged-edits-create-feedback.md) | Only flagged edits create feedback | Accepted | 2026-10-20 |
| [004](decisions/004-group-duplicate-implicit-feedback.md) | Group duplicate implicit feedback | Accepted | 2026-10-20 |
| [005](decisions/005-feedback-type-field-and-no-critical-flag.md) | Type field; no Critical flag | Accepted | 2026-10-20 |
| [006](decisions/006-resolution-note-required-to-close.md) | Resolution note required to close | Accepted | 2026-10-20 |
| [007](decisions/007-confidence-based-verification-ladder.md) | Confidence-based verification ladder | Accepted | 2026-10-20 |
| [008](decisions/008-long-term-review-date.md) | Long Term tickets carry a review date | Accepted | 2026-10-22 |
| [009](decisions/009-discuss-limit-and-overdue-reasons.md) | Discuss 3-working-day limit; reasons for overdue moves | Accepted | 2026-10-22 |
| [010](decisions/010-feature-and-area-tags.md) | Feature filter and Area field | Proposed | 2026-11-11 |

## History

- 2026-10-19: first draft (five statuses, To Do to Done).
- 2026-10-20: revised after Jordan's review; decisions 001–007.
- 2026-10-22: second review; decisions 008–009, priority definitions, manual merge, 20 MB attachments.
- 2026-11-11: decision 010, feature filter and Area field.
