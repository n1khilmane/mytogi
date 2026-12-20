# 003. Areas from the task, meetings in the load, decisions by title verb

- **Status:** Accepted
- **Date:** 2026-11-07
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md)

## Context

Three widgets needed a data source choice: the domain chart, next week's load, and the decision list.

## Decision

- **Domain chart:** group by the task's area (`Task.category`, the 7 domains on the row badge).
- **Load:** estimated task time plus Google Calendar meeting hours, against a per-user daily capacity (default 6 h).
- **Decisions:** open tasks whose title starts with Decide, Approve, Confirm, Sign off, Choose, Pick or Select.

## Why

- The area is already on every row and the rep can fix it. The `domain` column is filled only by the shadow classifier, which needs Gemini turned on.
- A rep's week is mostly meetings; task estimates alone would make every week look light. The `calendar.readonly` scope is already granted.
- The title check costs nothing and ships now.

## Alternatives considered

- **Turn on the architecture classifier for domains:** Gemini cost, and it isn't evaluated yet.
- **Task estimates only:** misleading, as above.
- **LLM decision flag at detection:** better, but it changes the detection prompt and needs an eval run.

## Consequences

- Tasks without an area show as "No area"; the chart improves as reps tag rows.
- The analytics request calls the Calendar API; it's cached for 30 minutes and fails soft.
- The decision list misses decisions phrased differently ("Go/no-go on…").
