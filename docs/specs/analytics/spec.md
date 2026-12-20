# Analytics page (UI v4)

| | |
| --- | --- |
| Status | In review |
| Owner | Nikhil |
| Last updated | 2026-11-07 |
| Review copy | None; this file is reviewed in its PR |
| Design | `Togi Dashboard v4 (1) - my and wooo finished 10192026.html`, Analytics page |
| Folder | [README](README.md) · [decisions](decisions/) |

## Summary

The Analytics page shows a rep how reliably they deliver, where their work goes, how long other people take, whether nudges help, how full next week is, and which decisions others are waiting on. It is the rep's own view; there is no manager view in v1. Every number is computed live from data Togi already stores, plus three new columns. The design's numbers were mock data; this spec defines what each one means.

## Shared rules

| Rule | Value |
| --- | --- |
| Range | 4 or 8 weeks (toggle). Weeks start Monday. The current, partial week counts as the last week. |
| Previous range | The same number of weeks immediately before the range. Used for the "vs previous" deltas. |
| Time zone | The viewer's time zone (the page sends the browser's IANA zone; unknown → UTC) for week and day boundaries. Due dates are stored as local times, so dates are compared in that zone. |
| "Mine" | A root task (`parentId` is null) that is not a waiting-on task. |
| "Waiting-on" (WOO) | A root task with `status = pending`, or a completed one whose `completedFromStatus` is `pending`. |
| Minimum data | A rate or average needs at least **5** items. Below that the API returns `value: null` with the count, and the page shows "—" and "Not enough data yet (n of 5)". The weekly bars, the slowest list and the decisions list are never hidden; the domain chart is a share, so it is gated too. |

## Metrics

| Widget | Definition |
| --- | --- |
| **Done on time** (KPI) | Mine tasks completed in the range that have an original due date. On time = completed on or before the original due date (compared as dates). Value = on time / total. Delta vs previous range, in points. Tasks without a due date are excluded. Auto-closed tasks count, using `completedAt`. |
| **Slipped now** (KPI) | Open mine tasks whose *current* due date is before today. Sub-line: the oldest one's days late. |
| **Waiting on others** (KPI) | WOO tasks completed in the range: average days from `createdAt` to `completedAt`. Delta vs previous range (lower is better). |
| **Next week's load** (KPI) | Total hours from the load chart vs 5 × daily capacity. |
| **Delivered vs slipped** | Per week in the range: mine tasks with an original due date completed that week, split into on time and late (same rule as the KPI). |
| **Where your commitments go** | Mine tasks created in the range, grouped by area (`Task.category`). Share of count. Tasks without an area show as "No area". |
| **Slowest to deliver** | WOO tasks completed in the range, grouped by the person waited on (the backing commitment's `counterpartyName`, else the task's `blocker` flag). Average days; top 5; a person needs at least 2 items. Amber when the average is above the rep's waiting-on default (`waitingOnDefaultDueDays`, default 7 days). |
| **Do nudges work?** | Two bars, each "share that reply within 2 days". **After a nudge:** follow-up drafts marked sent in the range; replied = an inbound email on the draft's thread from the counterparty within 48 h of `sentAt`. **No nudge:** WOO tasks (open or completed) whose backing commitment was created in the range, has a thread, and never had a sent follow-up; replied = an inbound email from the counterparty on that thread within 48 h of the commitment's `createdAt`. Items younger than 48 h are left out of both. |
| **Next week's load** (chart) | Monday to Friday of next week. Hours per day = estimated minutes of open mine tasks due that day + meeting hours that day, against the daily capacity line. Days above capacity are amber. Tasks with no estimate add 0 and are counted as "unestimated". |
| **Decisions waiting on you** | Open mine tasks whose title starts with Decide, Approve, Confirm, Sign off, Choose, Pick or Select. Count, oldest due date, and the 3 with the earliest due dates. |

### Meeting hours

Meetings come from the rep's primary Google Calendar via the existing `calendar.readonly` scope; no re-consent is needed. Counted: timed events (not all-day), not marked "free", and not declined by the rep. An event is clipped to its day. Results are cached in Redis for 30 minutes. If the calendar call fails, the chart shows task hours only and says the calendar is unavailable.

## Data and fields

| Field | Filled by | Why |
| --- | --- | --- |
| `tasks.originalDueDate` | A model hook: the first time a task gets a due date. Never changed after that. | On-time is judged against the first date, not a date the rep pushed later ([decision 001](decisions/001-on-time-uses-original-due-date.md)). |
| `tasks.completedFromStatus` | A model hook: the task's status just before it became `completed`. Cleared on reopen. | A completed task has lost its lane; this keeps "mine" and "waiting-on" apart after completion. |
| `users.dailyCapacityHours` | Settings → You. Empty = 6 hours. | Capacity line in the load chart. |

Backfill: `originalDueDate` = the current `dueDate` (earlier dates were never stored). `completedFromStatus` = `pending` for completed tasks that were closed from the waiting-on lane (`flags.prevStatus = pending`) or whose backing commitment is a counterparty commitment; otherwise the task's lane can't be known and it's treated as mine.

Nudges and replies need no new tracking: `followup_drafts.sentAt` and `emails_processed` (thread, sender, `processedAt`) already hold them. Known limit: `processedAt` is when Togi scanned the reply, not when it arrived, so a scan lag or a connect-time backfill can push a real reply outside the 48 h window. No receive date is stored today.

## Screens

Matches the design: header, range toggle, four KPI tiles, two rows of cards, and the decisions list. The page lives under the sidebar's Analytics item for UI v4 users. Tooltips state each definition in one line. The nudge card's tooltip adds "Shows correlation, not cause." Usage events: `v4.analytics.view`, `v4.analytics.range`.

## Tech notes

- `GET /api/analytics?weeks=4|8&tz=<IANA zone>` returns all widgets in one response. `ANALYTICS_API_ENABLED` (default on; read-only) is a kill switch: off = 404.
- Service: `backend/app/services/analytics/` (pure metric functions over a session, plus the calendar fetch).
- Migration `20261107_analytics_fields.py`: the three columns and the backfill.
- `PATCH /api/auth/me` accepts `dailyCapacityHours` (1–16). Only fields that are sent are changed.
- Frontend: `src/components/v4/Analytics.tsx`, hook `useAnalytics(weeks)`.

## Not in this version

- Manager or team view.
- An LLM decision classifier (v1 matches title verbs).
- The North Star metric (% high-risk commitments resolved before overdue): it needs the priority score, which is off.

## Open questions

- [ ] Should estimated due dates (Togi's guesses) count toward on-time once we can tell them apart on tasks?
- [ ] Should the decision list use a detection-time flag instead of title verbs?
