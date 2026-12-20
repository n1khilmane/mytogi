# 001. On-time uses the original due date

- **Status:** Accepted
- **Date:** 2026-11-07
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md)

## Context

A rep can move a due date as often as they like. If on-time used the current date, pushing a date the day before it is due would always count as on time, and the metric would say nothing.

## Decision

On-time compares `completedAt` with `tasks.originalDueDate`: the first due date the task ever had. Tasks with no due date are left out. Auto-closed tasks count. Estimated due dates count like any other date in v1.

## Why

- It measures what the rep promised, not what they last re-promised.
- Leaving out undated tasks avoids counting them as on time by default.

## Alternatives considered

- **Latest due date:** easy to game, as above.
- **Original date, but skip estimated dates:** fairer when Togi guessed the date, but tasks don't record where their date came from yet. Left as an open question.

## Consequences

- New column `tasks.originalDueDate`, set by a model hook. For tasks that existed before it, the current date is the best we have.
- Reps who often push dates will see a lower on-time rate than they expect. The tooltip says "by the first due date".
