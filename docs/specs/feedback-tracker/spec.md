# Feedback tracker

| | |
| --- | --- |
| Status | In review |
| Owner | Nikhil |
| Last updated | 2026-11-11 |
| Review copy | [Claude Docs](https://claude.ai/artifact/PFwZyzW1eqYPuQoALazgs3) (master until approved) |
| Prototype | [Clickable prototype](https://claude.ai/artifact/TGXgRLvsuo84RF7NzxX67W) (sample data; still the earlier five-status version) |
| Folder | [README](README.md) · [decisions](decisions/) · [diagrams](diagrams/) |

## Summary

We replace Canny and today's filter-heavy feedback dashboard with one tracker inside the togi web app. Feedback arrives two ways: implicitly, when a user corrects Togi, and explicitly, when someone on the team files it by hand. Every ticket moves through seven statuses, and no ticket sits in New for more than 2 working days.

Only the Togi team sees the board. Day to day, the team sets only status, priority and owner. Everything else fills in automatically, apart from a short note when a ticket closes and UI or Backend on manual tickets.

## What changed after review

Jordan reviewed the first draft on Oct 20 ([decisions 001–007](decisions/)):

| Area | First draft | Now |
| --- | --- | --- |
| Statuses | To Do, In Progress, In Review, Done, No Action Needed | New, In Progress, Discuss, Long Term, Verifying, Done, Archived |
| Edits | Every edit filed feedback | Only edits the user flags file feedback. All edits are still saved as test data |
| Duplicates | One ticket per correction | The same problem is grouped into one ticket with a case count |
| Type | Not tracked | Dismissed, Missed or Edited (automatic). UI or Backend (manual tickets) |
| Source | From Togi or From team | Intake channel, plus Togi inputs (what Togi saw) |
| Critical flag | Proposed | Dropped. Set priority to High on the dashboard |
| Team meeting | No clear role | Only tickets in Discuss go to the meeting |
| 96-hour rule | Due 96 hours after creation | Replaced by a 2-working-day limit on New |
| Closing | Nothing required | A note of what was done (Done) or why (Archived) |
| Who moves tickets out of New | Not defined | Nikhil and Anish |

A second review on Oct 22 added these ([decisions 008–009](decisions/)):

| Area | Before | Now |
| --- | --- | --- |
| Discuss | Raised at the next meeting | Means "needs discussion". Urgent ones are discussed async; overdue after 3 working days without a target date |
| Long Term | No way back | Required review date (default 1 month), plus an optional trigger or linked ticket that brings it back sooner |
| Overdue tickets | No record of why | Moving or re-dating one asks for a one-line reason, kept in the activity log |
| Duplicates | Grouped automatically only | Manual tickets and missed commitments are merged by hand with "Merge into another ticket" |
| Priority | Low / Medium / High | Defined: Low = nice to have, Medium = affects work, High = can't use Togi without it |
| Attachments | Up to 50 MB | Up to 20 MB (screenshots and short clips) |

## Workflow

Every ticket starts in New and must leave it within 2 working days. Clear fixes go straight through to Done; anything that needs a decision goes to Discuss, which means "needs discussion", not "wait for the meeting".

```mermaid
flowchart LR
    New -->|clear fix| InProgress[In Progress]
    InProgress --> Verifying --> Done
    InProgress -->|developer is certain| Done
    New -->|needs a decision| Discuss
    InProgress <-->|decided within 3 working days| Discuss
    Discuss --> LongTerm[Long Term]
    Discuss -->|won't fix| Archived
    LongTerm -->|review date or trigger| InProgress
    LongTerm --> Archived
```

Source: [diagrams/workflow.md](diagrams/workflow.md).

Any status can still move to any other; the arrows show the normal paths.

| Status | What it means | Moves here when | Filled on entry |
| --- | --- | --- | --- |
| New | Not looked at yet | Feedback arrives | Created date |
| In Progress | Being fixed | The fix is clear | Start date, the first time only |
| Discuss | Needs a team decision | The fix isn't straightforward | Nothing; decided within 3 working days (async is fine) |
| Long Term | Worth doing, but not now | The team parks it | Review date (required, default 1 month); optional trigger or linked ticket |
| Verifying | Fix shipped, being checked | The fix needs confirming | Current verification step |
| Done | Fixed and confirmed | Confirmed, or the developer is certain | What was done (required), completed date |
| Archived | Closed without a fix | Duplicate, not a real problem, or won't fix | Why (required), completed date |

Rules (reasons in [decisions/](decisions/)):

- Nikhil and Anish move tickets out of New. Jordan and Maya file and comment, but don't set fixes or timelines. This is team practice; the app lets anyone on the team allowlist move tickets.
- Small, clear fixes skip Discuss.
- Discuss is a need, not a wait. Urgent ones get discussed async (Slack) right away; anything in Discuss for more than 3 working days without a target date shows as overdue.
- Long Term tickets carry a review date and, optionally, what would bring them back sooner: free text ("after the UI detail bar ships") or a linked ticket. On the review date, or when the linked ticket closes, the ticket shows as "Due for review" and is raised at the next meeting.
- Fixes the developer is certain about can skip Verifying.
- Moving a ticket back to New clears its dates, note, verification step and review fields. Done and Archived tickets can be reopened.
- When an overdue ticket is moved or re-dated, the app asks for a one-line reason. It goes into the activity log so we can learn what causes delays.
- Every move is written to the activity log with who and when.
- No free-form tags. The queue sorts by status, type, priority, owner, feature (which part of Togi the ticket came from) and area (where the fix lives, set at triage). See [010](decisions/010-feature-and-area-tags.md).

## How feedback comes in

Feedback arrives two ways and lands in one queue.

**Implicit, from Togi.** Created when a user corrects Togi. It always counts as backend work.

- **Dismissed:** the user dismisses a suggestion and picks a reason from the existing dropdown.
- **Missed:** the user reports a commitment Togi didn't catch.
- **Edited:** only when the user flags the edit (see below).
- Undoing an auto-close also lands here, as Dismissed. When Togi detects a commitment is done (for example, you sent the deck), it closes it automatically; if the user reopens it, Togi got it wrong.
- Known no-fix cases, such as a plain "just clearing it" dismiss or an automatic confirmation, go straight to Archived, as today.

**Explicit, from the team.** Someone presses **New feedback** in the web app. They type a title and description, pick UI or Backend, and add screenshots or recordings. This replaces Canny. End users don't see the board and can't file free-form tickets in this version.

### Flagged edits

Edits no longer create feedback by default. Most edits are things Togi couldn't reasonably have known, so filing every one buried the real problems.

- After a user edits a suggested commitment, a small icon fades in on the card.
- Tapping it means "Togi should have known this." Only then is an Edited ticket created.
- The icon shows after any edit, including a single field. A wrong owner is usually a one-field edit.
- Every edit is still saved quietly with what changed. It doesn't create a ticket, but we keep it as test data.

### Grouping duplicates

One problem gets one ticket, however many users hit it.

- Togi feedback is matched automatically. A dismissal joins the open ticket with the same type and reason; a flagged edit joins the open ticket where the same fields were changed. Example: three users dismiss suggestions as "not a commitment" this week, so there is one ticket with 3 cases.
- Manual tickets and missed commitments are never matched automatically. When two people report the same bug, the team merges them by hand.
- The ticket shows a case count, such as "Wrong owner · 14 cases", and lists each case.
- **Merge into another ticket** (ticket panel, by FB number) moves a ticket and all its cases into another one. **Split out** turns a wrongly grouped case into its own ticket.
- If the matching ticket is already Done or Archived, a new case opens a new ticket linked to the old one. That's a sign the fix didn't hold. Not built yet: the new ticket opens, but without the link.
- Later, not in this version: AI suggests which open ticket a new case belongs to, and a person confirms.

## Ticket fields

Only the Togi team sees and edits tickets; users never set any of these fields. Day to day, the team sets only status, priority and owner. The writer adds the title, description and UI or Backend; whoever closes the ticket adds the note.

| Field | Who fills it | Notes |
| --- | --- | --- |
| Title | Writer, or Togi | Required on manual tickets. One line shown on the card |
| Description | Writer | Togi tickets show a "What happened" block instead |
| Status | Starts as New | See Workflow |
| Type | Automatic, or writer picks | Dismissed, Missed, Edited (automatic). UI or Backend (manual, required) |
| Intake channel | Automatic | Gmail sidebar, web app, Canny import |
| Feature | Automatic | Which part of Togi it came from, read from `pipeline`: Commitment detection, Completion detection, Waiting-on detection, Waiting-on closure, Manual |
| Area | Team | Where the fix lives: UI, Backend or Detection. Set at triage; empty = untagged. Manual tickets take it from their type |
| Togi inputs | Automatic | What Togi saw: the email subject today, Granola notes later |
| Priority | Team | Low = nice to have. Medium = affects work, but doesn't stop anyone using Togi. High = can't use Togi without it fixed, needs attention ASAP. Default Medium |
| Assignee | Team | Internal only: which of Nikhil or Anish is on it. Users never see or pick it |
| Start date | Automatic | Set the first time the ticket moves to In Progress |
| Target date | Team | Optional. When we expect it fixed |
| Cases | Automatic | Implicit tickets only: the count and list of grouped corrections |
| Verification step | Developer | Shown in Verifying: Internal, Founders, Beta or Everyone |
| Review on / trigger / linked ticket | Team | Long Term only: when to look again, and what brings it back sooner |
| Resolution note | Whoever closes it | Required for Done (what was done) and Archived (why). Add a PR link where there is one |
| Attachments | Team | PNG, JPG, GIF or WebP images and MP4, MOV or WebM videos, up to 20 MB each, added at creation or later. No SVG: it can carry script |
| Comments | Team | A simple thread on each ticket |

Every ticket also gets a short ID such as FB-131 that people can quote in Slack or a PR, plus an activity log.

## Screens

The Feedback section is one page with two views and two panels.

1. **Top bar.** Search (title, description, user's note, or FB-131), a Board / List switch and the New feedback button.
2. **Summary and filters.** Five counts: open, over 2 days in New, overdue, unassigned and due for review. Six filters: type, priority, feature, area (including Untagged), assignee and "Overdue only". The type filter lets someone pick up all UI tickets in one go.
3. **Board view.** Columns for New, In Progress, Discuss, Verifying and Done. Long Term and Archived sit behind a toggle so the board stays short. Each card shows its ID, type, title, priority, owner, deadline or review date, and case count. Drag a card to change its status. Each column loads up to 100 tickets.
4. **List view.** Every ticket in every status as a table (the newest 200), sortable by title, status, type, priority, assignee, start date and target date.
5. **Ticket panel.** Opens on the right. It holds the status, the fields, the description or "What happened" block, the cases, attachments, comments and activity log, all editable in place, plus "Merge into another ticket". Togi tickets keep the edit diff, email preview and model replay in a collapsed "Engineering details" section.
6. **New feedback form.** Title (required), description, UI or Backend (required), priority with its definition, assignee, target date and a drop area for images and videos. The ticket lands in New.
7. **Prompts.** Moving to Done or Archived asks for the resolution note; moving to Long Term asks for the review date and trigger; moving or re-dating an overdue ticket asks why it slipped.

On a phone the board scrolls sideways and the ticket panel fills the screen.

## Dates and the New limit

A ticket gets 2 working days in New; after that, its own target date takes over.

- **New limit:** 2 working days (Monday to Friday, counted in UTC days) from creation. After that the card shows "Over 2 days in New" in red and counts in the summary. This replaces the 96-hour rule.
- **Start date** is set to today the first time a ticket moves to In Progress. It is read-only. Moving back to New clears it.
- **Target date** is optional. The team sets or changes it, and each change is logged.
- **Overdue** means the target date has passed and the ticket is in New, In Progress, Discuss or Verifying, or a Discuss ticket without a target date has waited more than 3 working days. The card date turns red. Moving or re-dating it asks why it slipped.
- **Due soon** means the target date is today or tomorrow. The card date turns amber.
- Long Term, Done and Archived tickets are never overdue. Long Term shows "Due for review" instead, with its own count in the summary.
- Grouped cases never go red; their ticket does.
- Alerts stay inside the dashboard: the summary counts and the badge on the Feedback menu item. No Slack or email alerts in this version.

## Verifying fixes

How widely we test a fix depends on how sure we are. The more certain the fix, the more steps it skips.

| Step | Who checks | Cost if the fix is wrong |
| --- | --- | --- |
| 1. Internal | Dev team, in a sandbox | Almost none |
| 2. Founders | Jordan and Maya | Low |
| 3. Beta | Power users enrolled in betas | Higher |
| 4. Everyone | All users | Highest |

- The developer picks the starting step and moves the fix along. A fix we're certain about goes straight to Done.
- The tracker only records the current step. Building the sandbox and the beta group are separate projects, planned outside this spec.
- The sandbox would replay saved Togi inputs and saved edits against a fix. Every ticket we close adds a test case to it.

## Retiring Canny

We move every Canny post over once with a CSV import, then stop using Canny.

1. Freeze Canny: announce a cutover date and stop filing new posts there.
2. Export the board from Canny as CSV: posts, plus comments if wanted.
3. Run the import script once with both files, `--dry-run` first. Each post becomes a manual ticket with an activity entry "Imported from Canny" and a link back to the original post.
4. Go through the imported Long Term tickets in one team meeting, pull up what matters and set UI or Backend. Then archive the Canny board.

Mapping as built in `backend/scripts/import_canny.py`. Check the column names against a real export first:

| Canny | New tracker |
| --- | --- |
| Title | Title |
| Details | Description |
| Status: open, under review, planned | Long Term, review date 1 month out, trigger "review at the import meeting". A bulk import doesn't break the 2-day limit on New |
| Status: in progress | In Progress, start date = import day |
| Status: complete (built, waiting for founder check) | Verifying, at the Founders step |
| Status: closed | Done, with the note "Imported from Canny" |
| Any other status | Long Term; the script lists them |
| Owner | Assignee, matched by email when the owner is on the team; blank otherwise |
| ETA | Target date if still ahead. A past ETA goes into the description, so the ticket isn't overdue on import day |
| Created date | Created date |
| Type | Backend, plus a line asking to check UI or Backend in the import review (the field is required) |
| Tags, category, votes | Added to the description as one line, not kept as fields |
| Comments | Comments, with the original author's name in the text |
| Images in a post | Not imported. Re-attach by hand where needed |

A re-run skips posts already imported, matched on the Canny post id. Comments attach only to posts created in the same run, so pass both files together.

## Tech notes

Implemented in PRs #77–#82, #84 and #85, plus the review fixes in #86, stacked on `dev`. Paths are checked against the code.

**Backend**

- Model `SuggestionFeedback` (`backend/app/models/feedback.py`). Columns added: `ticketNumber` (FB-n), `title`, `body`, `intakeChannel`, `priority`, `assigneeId`, `devStartDate`, `completedAt`, `resolutionNote`, `verifyStep`, `groupId`, `userFlagged`, `reviewOn`, `reviewTrigger`, `reviewAfterId`. New tables `feedback_comments`, `feedback_attachments` and `feedback_events`.
- The `before_insert` listener does three things:
    - Auto-archives known no-fix rows.
    - Defaults `userFlagged` on edits (`FEEDBACK_EDIT_FLAG_REQUIRED`).
    - Groups the row into an open ticket (`find_group_ticket`).
- `ticket_criteria()` defines a board ticket: not a case, not an unflagged edit.
- Helpers (`backend/app/feedback_helpers.py`): `DEV_STATUSES`, `ticket_type`, `derive_title`, `new_limit_date`, `discuss_limit_date`, `feedback_sla`, and the SQL mirrors `feedback_sla_criteria`, `feedback_new_over_criteria` and `due_for_review_criteria`.
- Routes (`backend/app/routes/feedback.py`). All team-only via `require_feedback_team` (`FEEDBACK_TEAM_USER_IDS`) except where marked:
    - `/access`: any user.
    - `/team`.
    - `/dashboard`: filters `devStatus`, `ticketType`, `priority`, `flow` (`commitments | completions | waiting_on | closure | manual`), `area` (`ui | backend | detection | none`), `assigneeId`, `q`, `sla`, `review=due`, `includeCases`.
    - `/dashboard/stats`.
    - `PATCH /{id}/status`, `PATCH /{id}`: both accept `overdueReason`; `PATCH /{id}` also takes `area`.
    - `/{id}/cases`, `POST /{id}/move-case`.
    - `POST /manual`.
    - `/{id}/comments`, `/{id}/events`, `/{id}/attachments`, `/attachments/{id}`.
    - `POST /flag-edit`: any user, own commitments.
- Attachments: `backend/app/services/feedback_uploads.py` on local disk (`FEEDBACK_UPLOAD_DIR`, `FEEDBACK_UPLOAD_MAX_MB`), with an explicit MIME allow-list. Prod uses the Docker volume `feedback_uploads`; nginx `client_max_body_size` is 30M.
- Migrations: `c8f1e2a3b4d5` (statuses + fields), `d9a2b3c4e5f6` (comments, attachments, events), `e1b3c5d7f9a2` (ticket numbers), `b7e3a1f4c2d8` (area, backfilled for manual tickets). Roll back from a database dump: downgrading `c8f1e2a3b4d5` leaves manual tickets the old code can't load.
- Canny import: `backend/scripts/import_canny.py` (idempotent, `--dry-run`).

**Settings**

| Setting | Default | Meaning |
| --- | --- | --- |
| `FEEDBACK_TEAM_USER_IDS` | empty (nobody) | Comma-separated user ids allowed on the dashboard (ids, not emails: security audit 2026-10-30) |
| `FEEDBACK_NEW_LIMIT_WORKDAYS` | 2 | The New limit |
| `FEEDBACK_DISCUSS_LIMIT_WORKDAYS` | 3 | Discuss without a target date is overdue after this |
| `FEEDBACK_LONG_TERM_REVIEW_DAYS` | 30 | Default Long Term review date |
| `FEEDBACK_SLA_START_AT` | none | Rows created before this have no New limit; set to the deploy time |
| `FEEDBACK_EDIT_FLAG_REQUIRED` | false | Turn on once the extension with the flag icon is live |
| `FEEDBACK_UPLOAD_DIR` / `FEEDBACK_UPLOAD_MAX_MB` | `uploads/feedback` / 20 | Attachment storage |

**Web app**: `src/pages/FeedbackDashboard.tsx` and `src/components/feedback/` (board, list, ticket panel, dialogs). Hooks are in `src/hooks/useFeedbackTracker.ts`.

**Chrome extension**: `chrome-extension/src/sidebar/cards/CommitmentCard.tsx` shows "Should Togi have known this?" after an edit and calls `flagEdit` (`chrome-extension/src/lib/api.ts`).

**Storage for attachments.** Local disk on the droplet now. If the backend moves to DigitalOcean App Platform (non-persistent disk), swap `feedback_uploads.py` for Spaces.

## Not in this version

End users seeing ticket status, Slack or email alerts, tags, voting, a public roadmap, AI grouping, the beta group and the verification sandbox.

**Ideas for later** (from review):

- Timeline view (Trello-like) showing start-to-target spans, once enough tickets carry both dates.
- Chat intake for users: a support chat that answers basic questions, asks for a screenshot when needed, and follows up by email; eventually Togi groups and classifies most inquiries itself.
- Tell the reporter when it's fixed: notify the user whose feedback led to a ticket when it reaches Done.

## Open questions

- [ ] **Edit flag placement and look.** Being prototyped by the team; a placeholder ships in the extension.
- [ ] **Where attachments live.** Droplet volume today; needs DigitalOcean Spaces if the backend runs on App Platform.
- [ ] **Cutover date** for freezing Canny. About half a day of work once we have the export.
