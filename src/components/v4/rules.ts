/**
 * UI v4 ("Togi Dashboard v4") pure rules for the My commitments and Waiting on others lists.
 * No React here so every rule is unit-tested (rules.test.ts).
 */
import type { BackendCommitment } from '@/lib/api';
import type { Task } from '@/types/task';

/** Kill switch: the v4 lists render unless localStorage `togi_ui_v4` is "false". */
export function getUiV4Enabled(): boolean {
  try { return localStorage.getItem('togi_ui_v4') !== 'false'; } catch { return true; }
}

export const BAR = { overdue: '#e11d48', soon: '#f0b429' } as const;

/** Whole days from today (local midnight) to `d`: 0 = today, 1 = tomorrow, -1 = yesterday. */
export function daysUntil(d?: Date | string | null, now: Date = new Date()): number | null {
  if (!d) return null;
  const x = typeof d === 'string' ? new Date(d) : d;
  if (isNaN(x.getTime())) return null;
  const a = new Date(now); a.setHours(0, 0, 0, 0);
  const b = new Date(x); b.setHours(0, 0, 0, 0);
  return Math.round((b.getTime() - a.getTime()) / 86_400_000);
}

/**
 * 3px left bar. Interim rule until the priority score replaces it:
 * red = overdue, yellow = due today or tomorrow, otherwise none (white card).
 */
export function barColor(due: Date | string | null | undefined, done: boolean, now: Date = new Date()): string | null {
  if (done) return null;
  const n = daysUntil(due, now);
  if (n == null) return null;
  if (n < 0) return BAR.overdue;
  if (n <= 1) return BAR.soon;
  return null;
}

/** Row due cell: "Today", "Tmr", "M/D", "—" when none. */
export function dueLabel(due: Date | string | null | undefined, now: Date = new Date()): string {
  const n = daysUntil(due, now);
  if (n == null) return '—';
  if (n === 0) return 'Today';
  if (n === 1) return 'Tmr';
  const x = typeof due === 'string' ? new Date(due) : (due as Date);
  return `${x.getMonth() + 1}/${x.getDate()}`;
}

export const isDone = (t: Task) => t.status === 'completed';
/** Yours = not pending (pending tasks are Waiting on others), roots only. */
export const isYours = (t: Task) => t.status !== 'pending' && !t.parentId;

/** Focus view = due within a day (incl. overdue) OR placed in the top 3. */
export function isFocus(t: Task, rank: number | null, now: Date = new Date()): boolean {
  const n = daysUntil(t.dueDate, now);
  return (n != null && n <= 1) || (rank != null && rank <= 3);
}

/** "Show in rows" eye-popover columns. */
export interface RowColumns { area: boolean; link: boolean; source: boolean; due: boolean; reasoning: boolean; estimate: boolean; completed: boolean }
export const DEFAULT_COLUMNS: RowColumns = { area: true, link: true, source: true, due: true, reasoning: true, estimate: false, completed: false };
export const COLUMN_LABELS: [keyof RowColumns, string][] = [
  ['area', 'Area'], ['link', 'Link'], ['source', 'Source thread'], ['due', 'Due date'],
  ['reasoning', 'AI reasoning'], ['estimate', 'Estimate (min)'], ['completed', 'Completed'],
];

/** Composer due presets → a date (local 17:00 so "today" never reads as overdue). */
export const DUE_PRESETS: [string, number | null][] = [
  ['Today', 0], ['Tomorrow', 1], ['In 3 days', 3], ['Next week', 7], ['In two weeks', 14], ['No date', null],
];
export function presetDate(days: number | null, now: Date = new Date()): Date | undefined {
  if (days == null) return undefined;
  const d = new Date(now); d.setDate(d.getDate() + days); d.setHours(17, 0, 0, 0);
  return d;
}

export type SortMode = 'priority' | 'due' | 'areas';

const dueKey = (t: Task) => (t.dueDate ? new Date(t.dueDate).getTime() : Number.POSITIVE_INFINITY);
const ordKey = (t: Task) => (t.agendaOrder == null ? Number.POSITIVE_INFINITY : t.agendaOrder);

/** Priority = user placement then due; Due date = due then placement. Done last, unplaced after placed. */
export function sortCommitments(tasks: Task[], mode: SortMode): Task[] {
  const primary = mode === 'due' ? dueKey : ordKey;
  const secondary = mode === 'due' ? ordKey : dueKey;
  return [...tasks].sort((a, b) =>
    Number(isDone(a)) - Number(isDone(b)) ||
    primary(a) - primary(b) ||
    secondary(a) - secondary(b) ||
    a.title.localeCompare(b.title));
}

/** 1-based rank among placed, open roots; null when unplaced. */
export function rankMap(tasks: Task[]): Map<string, number> {
  const placed = tasks.filter(t => t.agendaOrder != null && !isDone(t)).sort((a, b) => ordKey(a) - ordKey(b));
  return new Map(placed.map((t, i) => [t.id, i + 1]));
}

/** Open roots without an agenda position — the "To sort" queue. Includes detected commitments
 *  accepted in the Gmail overlay without a position (plain Accept), else they'd sink unnumbered. */
export const toSort = (tasks: Task[]) => tasks.filter(t => t.agendaOrder == null && !isDone(t) && !t.parentId);

export function dueCounts(tasks: Task[], now: Date = new Date()): { due: number; late: number } {
  let due = 0, late = 0;
  for (const t of tasks) {
    if (isDone(t)) continue;
    const n = daysUntil(t.dueDate, now);
    if (n == null) continue;
    if (n < 0) late++;
    else if (n === 0) due++;
  }
  return { due, late };
}

export function matchesQuery(t: Task, q: string): boolean {
  const s = q.trim().toLowerCase();
  if (!s) return true;
  return [t.title, t.description, t.area, t.sourceSubject, t.notes].some(v => v?.toLowerCase().includes(s));
}

/** Waiting on others = pending roots. */
export const isWoo = (t: Task) => t.status === 'pending' && !t.parentId;

/** Who holds the ask: v14 holder → manual blocker → detected counterparty. */
export function holderName(t: Task, c?: BackendCommitment): string {
  if (c?.holder && !c.holder.isMe) return (c.holder.name || c.holder.email || '').trim() || 'Them';
  return t.blocker?.personName || c?.counterpartyName || c?.counterpartyEmailOrDomain || 'Them';
}
/** Every person the ask waits on (primary first) — `c.holders` when the item has several. */
export function holderNames(t: Task, c?: BackendCommitment): string[] {
  const many = (c?.holders ?? []).filter((h) => !h.isMe).map((h) => (h.name || h.email || '').trim()).filter(Boolean);
  return many.length > 1 ? many : [holderName(t, c)];
}
/** The backend computes the one label (Initiative → project label → context, never a person). */
export const initiativeName = (c?: BackendCommitment) => c?.initiativeName || null;
/** Waiting-on lines run on the expected date: the explicit date, else Togi's estimate (createdAt + default days). */
export const expectedDate = (t: Task): Date | undefined => t.dueDate ?? t.inferredDueDate;

/** Line bar on the expected date. An estimate is never "late": a passed estimate shows amber, only an explicit date goes red. */
export function wooBar(t: Task, now: Date = new Date()): string | null {
  const c = barColor(expectedDate(t), isDone(t), now);
  return c === BAR.overdue && !t.dueDate ? BAR.soon : c;
}

/** "N due · M late" for waiting-on: late = explicit date passed; due = today, or an estimate that has passed. */
export function wooDueCounts(tasks: Task[], now: Date = new Date()): { due: number; late: number } {
  let due = 0, late = 0;
  for (const t of tasks) {
    if (isDone(t)) continue;
    const n = daysUntil(expectedDate(t), now);
    if (n == null) continue;
    if (n < 0) { if (t.dueDate) late++; else due++; }
    else if (n === 0) due++;
  }
  return { due, late };
}

/** Nudge prefill names a date only when it is explicit — an estimate is Togi's guess, not a date the other side agreed to. */
export const defaultDraft = (first: string, due?: Date) =>
  `Hi ${first} — quick check on this one. Still on track${due ? ` for ${due.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}` : ''}?`;

/** Waiting-on-others card: one per initiative (falls back to the task's own id when unassigned). */
export interface WooGroup { key: string; label: string; asks: Task[] }

export function groupWoo(tasks: Task[], initiativeOf: (t: Task) => string | null | undefined): WooGroup[] {
  const groups = new Map<string, WooGroup>();
  for (const t of tasks) {
    const init = initiativeOf(t)?.trim();
    const key = init ? `init:${init}` : `task:${t.id}`;
    const g = groups.get(key) ?? { key, label: init || t.title, asks: [] };
    g.asks.push(t);
    groups.set(key, g);
  }
  for (const g of groups.values()) g.asks.sort((a, b) => dueKey(a) - dueKey(b));
  return [...groups.values()];
}

/** A card's position-holder in the WOO lane: its best-ranked placed ask, else its lead
 *  (soonest expected) ask. Dragging a card re-places this ask. */
export function cardAnchor(g: WooGroup): Task {
  const placed = g.asks.filter((a) => a.agendaOrder != null).sort((a, b) => ordKey(a) - ordKey(b));
  return placed[0] ?? g.asks[0];
}

/** WOO cards: Priority = manual order (card = its best-ranked ask; unplaced after placed,
 *  then soonest expected date); Due date / Areas = soonest expected date. */
export function sortWooGroups(groups: WooGroup[], mode: SortMode): WooGroup[] {
  const ord = (g: WooGroup) => ordKey(cardAnchor(g));
  const due = (g: WooGroup) => { const d = expectedDate(g.asks[0]); return d ? new Date(d).getTime() : Number.POSITIVE_INFINITY; };
  return [...groups].sort((a, b) =>
    (mode === 'priority' ? ord(a) - ord(b) : 0) ||
    due(a) - due(b) ||
    a.label.localeCompare(b.label));
}

/** "+ 1 other" / "+ 2 others" / "− less". */
export const moreLabel = (n: number, open: boolean) => (open ? '− less' : `+ ${n} other${n > 1 ? 's' : ''}`);

/** Card bar = worst ask: any overdue → red, else any due today/tomorrow → yellow. */
export function groupBar(asks: Task[], now: Date = new Date(), barOf: (t: Task, now: Date) => string | null = (a, n) => barColor(a.dueDate, isDone(a), n)): string | null {
  const bars = asks.map(a => barOf(a, now));
  if (bars.includes(BAR.overdue)) return BAR.overdue;
  if (bars.includes(BAR.soon)) return BAR.soon;
  return null;
}

/** "Jenna", "Jenna & Colin", "Jenna + 2 others" (first name only with 3+). */
export function whoText(names: string[]): string {
  const u = [...new Set(names.filter(Boolean))];
  if (u.length <= 1) return u[0] ?? '';
  if (u.length === 2) return u.join(' & ');
  return `${u[0].split(/\s+/)[0]} + ${u.length - 1} others`;
}

/** To-sort hit zones on a row: top 30% = insert above, bottom 30% = insert below, middle = subtask. */
export type Zone = 'before' | 'after' | 'nest';
export function zoneOf(fraction: number, allowNest = true): Zone {
  if (fraction < 0.3) return 'before';
  if (fraction > 0.7 || !allowNest) return fraction < 0.5 ? 'before' : 'after';
  return 'nest';
}

export type Placement = { kind: 'position'; position: number } | { kind: 'nest'; parentId: string };
/** Where a click on row (rank, id) in `zone` places the item being sorted. */
export function placementFor(zone: Zone, rank: number, rowId: string): Placement {
  if (zone === 'nest') return { kind: 'nest', parentId: rowId };
  return { kind: 'position', position: zone === 'before' ? rank : rank + 1 };
}

/** Tray queue: user-pulled ids first (in pull order), then the rest oldest-first. */
export function orderQueue(unsorted: Task[], pulled: string[]): Task[] {
  const idx = new Map(pulled.map((id, i) => [id, i]));
  return [...unsorted].sort((a, b) =>
    (idx.get(a.id) ?? Infinity) - (idx.get(b.id) ?? Infinity) ||
    new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime());
}

/** Blank add: the untitled row the composer created is dropped unless the user gave it a title,
 *  subtasks or a backing commitment. A row the list hasn't loaded yet is still blank. */
export const isDiscardableBlank = (tasks: Task[], id: string): boolean => {
  const t = tasks.find((x) => x.id === id);
  if (!t) return true;
  return !t.title.trim() && !t.commitmentId && !tasks.some((x) => x.parentId === id);
};
