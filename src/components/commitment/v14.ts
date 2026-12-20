/**
 * Rollout 06 ("Full set v14") tokens + pure helpers for the dashboard detail panel.
 * Same values as chrome-extension/src/sidebar/ui/tokens.ts so the panel and the Gmail
 * card read as one design. Inline styles on purpose: the panel is 380px of fixed
 * geometry (32px rows, 1fr/132px grid) that Tailwind utilities would only obscure.
 */
import type { BackendCommitment } from '@/lib/api';
import type { Task } from '@/types/task';

export const C = {
  violet: '#7C5CFF',
  violetSoft: '#f3f0ff',
  indigo: '#4560ed',
  text: '#111827',
  text2: '#576175',
  text3: '#3b4456',
  muted: '#6b7280',
  muted2: '#9ca3af',
  icon: '#717a8a',
  iconDim: '#b6bbc7',
  iconFaint: '#c4c9d4',
  border: '#e5e7eb',
  hover: '#f9fafb',
  avatarBg: '#e5e7eb',
  red: '#ef4444',
  redBorder: '#fecaca',
  amber: '#f59e0b',
  amberText: '#b45309',
  amberBorder: '#fde68a',
  green: '#16a34a',
  greenText: '#166534',
  greenFill: '#f6fdf8',
  greenBorder: '#bbf7d0',
} as const;

export const SHADOW = '0 1px 2px rgba(15,23,41,.05)';
export const PANEL_WIDTH = 380;
/** Grid-row icon props + the one-line cell text style. */
export const ICON = { size: 16, color: C.icon, strokeWidth: 1.75 } as const;
export const cellText = { minWidth: 0, fontSize: 13, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' } as const;

/** Kill switch: the v14 panels render unless localStorage `togi_ui_v14` is "false". */
export function getUiV14Enabled(): boolean {
  try { return localStorage.getItem('togi_ui_v14') !== 'false'; } catch { return true; }
}

export type Kind = 'yours' | 'woo';
export type Stage = 'accepted' | 'completed';
export interface Person { name: string; initials: string; isMe: boolean; email?: string | null }

/** holder.isMe → yours; else waiting on others. Without the display row (backend flag
 *  off) a pending task is the awaiting list's definition of a WOO. */
export function kindOf(task: Task, display?: BackendCommitment | null): Kind {
  if (display?.holder) return display.holder.isMe ? 'yours' : 'woo';
  return task.status === 'pending' || !!task.blocker || !!task.awaitingParty ? 'woo' : 'yours';
}

/** holder → owner, plus the v4 "owed to" on your own commitments (you when unset) and, on a
 *  waiting-on item, every holder (`display.holders`, primary first; falls back to [holder]). */
export function peopleOf(task: Task, kind: Kind, me: Person, display?: BackendCommitment | null): { holder: Person; owner: Person; owedTo: Person; holders: Person[] } {
  const toPerson = (r: { name?: string | null; email?: string | null; isMe: boolean }): Person =>
    r.isMe ? me : { name: (r.name ?? '').trim() || r.email || 'Them', initials: initials(r.name, r.email), isMe: false, email: r.email };
  const owedTo = display?.owedTo ? toPerson(display.owedTo) : me;
  if (display?.holder && display.owner) {
    const holder = toPerson(display.holder);
    const holders = (display.holders?.length ?? 0) > 1 ? display.holders!.map(toPerson) : [holder];
    return { holder, owner: toPerson(display.owner), owedTo, holders };
  }
  const them: Person = {
    name: task.blocker?.personName || display?.counterpartyName || display?.counterpartyEmailOrDomain || 'Them',
    initials: task.blocker?.personInitials || initials(task.blocker?.personName || display?.counterpartyName, display?.counterpartyEmailOrDomain),
    isMe: false,
    email: display?.counterpartyEmailOrDomain,
  };
  const projectOwner: Person | null = display?.projectOwner
    ? { name: display.projectOwner, initials: initials(display.projectOwner), isMe: false }
    : null;
  const owner = display?.userIsOwner === false && projectOwner ? projectOwner : me;
  return kind === 'woo' ? { holder: them, owner, owedTo, holders: [them] } : { holder: me, owner, owedTo, holders: [me] };
}

/** 3px left bar: red = due past · amber = awaiting · grey. Never on completed. */
export function urgencyColor(kind: Kind, stage: Stage, due?: Date): string | null {
  if (stage === 'completed') return null;
  if (due && isPast(due)) return C.red;
  return kind === 'woo' ? C.amber : C.iconDim;
}

export function initials(name?: string | null, email?: string | null): string {
  const n = (name ?? '').trim();
  if (n) {
    const parts = n.split(/\s+/).filter(Boolean);
    return (parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : n.slice(0, 2)).toUpperCase();
  }
  const local = (email ?? '').split('@')[0];
  return local ? local.slice(0, 2).toUpperCase() : '?';
}

export function hexAlpha(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

/** "Sep 5" — the spec's compact date. */
export function fmtDate(d?: Date | string | null): string {
  const x = typeof d === 'string' ? new Date(d) : d;
  return x && !isNaN(x.getTime()) ? x.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
}

/** Strictly before today (date granularity). */
export function isPast(d?: Date | string | null): boolean {
  const x = typeof d === 'string' ? new Date(d) : d;
  if (!x || isNaN(x.getTime())) return false;
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const y = new Date(x); y.setHours(0, 0, 0, 0);
  return y.getTime() < t.getTime();
}

/** 20 → "20 min", 90 → "1 h 30 min", 120 → "2 h". */
export function fmtMinutes(n?: number | null): string {
  if (n == null || !Number.isFinite(n) || n <= 0) return '';
  const h = Math.floor(n / 60), m = n % 60;
  if (!h) return `${m} min`;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** Free-text estimate → minutes: "20", "20m", "1h", "1h30", "1.5h", "1:30". */
export function parseEstimate(text: string): number | null {
  const s = text.trim().toLowerCase();
  if (!s) return null;
  let m: RegExpExecArray | null;
  if ((m = /^(\d+):(\d{1,2})$/.exec(s))) return +m[1] * 60 + +m[2];
  if ((m = /^(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?\s*(\d+)?\s*(?:m|min|mins)?$/.exec(s))) {
    return Math.round(+m[1] * 60 + (m[2] ? +m[2] : 0));
  }
  if ((m = /^(\d+(?:\.\d+)?)\s*(?:m|min|mins|minutes)?$/.exec(s))) return Math.round(+m[1]);
  return null;
}

/** Completed-card evidence line. */
export function evidenceText(display: BackendCommitment | null | undefined, kind: Kind, who: string): { text: string; link: boolean } {
  switch (display?.closureChannel) {
    case 'outbound_match': return { text: 'Closed from your reply', link: true };
    case 'inbound_implicit': return { text: kind === 'woo' ? `Closed from ${who}'s reply` : 'Closed from their reply', link: true };
    case 'task_cascade': return { text: 'Completed on the dashboard', link: false };
    default: return { text: 'Marked complete', link: !!display?.closureArtifactId };
  }
}
