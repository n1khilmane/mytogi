import type { Task } from '@/types/task';
import { differenceInCalendarDays } from 'date-fns';

/**
 * Single source of truth for the awaiting-list derived counts — "to nudge" and
 * "late". The dashboard computes each in two places (the stats-strip sub-counts
 * and the Awaiting view's filters). They used to diverge — the header could say
 * "8 to nudge" / "3 late" while the filters showed 1 / 0 — so both import from here.
 */

/** Follow-up action an awaiting task should surface (drives the Awaiting row CTA
 *  and whether it counts toward "to nudge"). null = nothing due yet. */
type PillState = 'needed' | 'reviewDraft' | 'escalate';

const DAY_MS = 24 * 60 * 60 * 1000;

/** Whole days an item has been awaiting. Uses the explicit paused-since stamp
 *  when present, else falls back to when the commitment was created — the same
 *  "waiting since" the Awaiting list sorts by. Many waiting-on rows never get a
 *  `pendingSince`, so without this fallback they read as 0 days old and drop out
 *  of the nudge count entirely. */
function awaitingDays(task: Task, now: number = Date.now()): number {
  const since = (task.pendingSince ?? task.createdAt)?.getTime();
  return since ? Math.floor((now - since) / DAY_MS) : 0;
}

/** The follow-up pill an awaiting task should show, or null if none is due.
 *  Shared by the stat strip and the Awaiting filter so the count always matches
 *  the rows shown. */
export function getPillState(task: Task, now: number = Date.now()): PillState | null {
  if ((task.followUpsSent ?? 0) >= 3) return 'escalate';
  if (task.followUpDraftReady) return 'reviewDraft';
  return awaitingDays(task, now) >= 5 ? 'needed' : null;
}

/** Convenience predicate — does this awaiting item need a nudge right now. */
export function needsFollowUp(task: Task, now: number = Date.now()): boolean {
  return getPillState(task, now) !== null;
}

/** Days overdue vs the EXPLICIT due date only (inferred/estimated dates are soft
 *  and never count as late), by CALENDAR DAY — so an item due *today* is "due
 *  today", not late. null = no explicit due date, or not overdue yet. Shared by
 *  the stat strip's "late" count and the Awaiting "Late" filter so they agree. */
export function lateDays(task: Task, now: Date = new Date()): number | null {
  if (!task.dueDate) return null;
  const d = -differenceInCalendarDays(task.dueDate, now);
  return d > 0 ? d : null;
}

/** Whether an item is overdue (calendar-day, explicit due date only). */
export function isLate(task: Task, now?: Date): boolean {
  return lateDays(task, now) !== null;
}

/** The dashboard's working set: not completed, not awaiting (pending), not an
 *  unscored draft. Deliberately INCLUDES roots with no agenda position yet (the
 *  "to order" queue). Shared by the stat strip's "N today / N late" counts and the
 *  due-date filtered list, so the count always equals the rows shown — they
 *  diverged once the list started hiding unordered roots ("2 late" → empty list). */
export function isActionable(task: Task): boolean {
  return task.status !== 'completed' && task.status !== 'pending' && !task.unscored;
}
