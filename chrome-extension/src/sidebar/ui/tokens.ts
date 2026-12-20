/**
 * Design tokens for the v14 sidebar (rollout 06). Values are the ones used by the
 * card markup in the design handoff ("Full set v14"); the DS token file is the
 * broader palette. One place for every colour the cards use — no more per-file
 * TOGI_PURPLE constants.
 */
import { DOMAINS, DOMAIN_NAMES } from '../../../../src/components/v4/tokens';

export const C = {
  violet: '#7C5CFF',
  violetHover: '#6a4bf0',
  violetDash: '#c4b5fd',     // suggested card border, position chooser border
  violet300: '#a78bfa',      // checking-strip dot
  violetTint: '#faf9ff',     // checking strip bg
  violetTintBorder: '#ede9fe',
  violetText: '#6b4fd8',     // checking strip text
  violetSoft: '#f3f0ff',     // chooser highlight row, chip hover
  indigo: '#4560ed',         // current-user avatar

  text: '#111827',
  text2: '#576175',          // description, ghost buttons
  text3: '#3b4456',          // activity text, tray buttons
  muted: '#6b7280',          // eyebrows, counts
  muted2: '#9ca3af',         // placeholders, carets, dismiss
  icon: '#717a8a',           // row icons
  iconDim: '#b6bbc7',        // grey urgency bar, trash
  iconFaint: '#c4c9d4',      // who-strip arrow, "no link"

  border: '#e5e7eb',
  borderStrong: '#dfe3ea',
  hover: '#f9fafb',
  hoverStrong: '#f3f4f6',
  avatarBg: '#e5e7eb',
  white: '#fff',

  red: '#ef4444',
  redBorder: '#fecaca',
  amber: '#f59e0b',
  amberText: '#b45309',
  amberBorder: '#fde68a',
  green: '#16a34a',
  greenText: '#166534',
  greenFill: '#f6fdf8',
  greenBorder: '#bbf7d0',
  green500: '#22c55e',
} as const;

export const R = { card: 8, chip: 6, row: 4, tile: 3 } as const;
export const SHADOW = '0 1px 2px rgba(15,23,41,.05)';
export const FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif";

/** Legacy (pre-v4) area values still stored on old tasks keep their colour. */
const LEGACY_AREA_COLORS: Record<string, string> = {
  Deals: '#2474f5', Support: '#7a63ee', Internal: '#22c55e', Events: '#f59e0b',
  Travel: '#f59e0b', Logistics: '#14b8a6', 'Logistics & Ops': '#14b8a6', Marketing: '#ec4899',
};
/** Areas offered by every Area select = the web dashboard's commercial domains
 *  (src/components/v4/tokens.ts, imported so the two never drift). */
export const AREAS: readonly string[] = DOMAIN_NAMES;
export function areaColor(area?: string | null): string {
  return (area && (DOMAINS[area]?.color ?? LEGACY_AREA_COLORS[area])) || '#949aaa';
}
export function hexAlpha(hex: string, alpha: number): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

/** "Sep 5" — the spec's compact date. Accepts ISO datetime or YYYY-MM-DD. */
export function fmtDate(iso?: string | null): string {
  const d = parseDate(iso);
  return d ? d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : '';
}
/** Date-only parse: a bare YYYY-MM-DD is local midnight, not UTC (no off-by-one). */
export function parseDate(iso?: string | null): Date | null {
  if (!iso) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(iso);
  return isNaN(d.getTime()) ? null : d;
}
/** Strictly before today (date granularity). */
export function isPast(iso?: string | null): boolean {
  const d = parseDate(iso);
  if (!d) return false;
  const t = new Date(); t.setHours(0, 0, 0, 0);
  d.setHours(0, 0, 0, 0);
  return d.getTime() < t.getTime();
}
/** ISO/datetime → YYYY-MM-DD for date inputs. */
export function toDateInput(iso?: string | null): string {
  const d = parseDate(iso);
  if (!d) return '';
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** 20 → "20 min", 90 → "1 h 30 min", 120 → "2 h". */
export function fmtMinutes(n?: number | null): string {
  if (n == null || !Number.isFinite(n) || n <= 0) return '';
  const h = Math.floor(n / 60), m = n % 60;
  if (!h) return `${m} min`;
  return m ? `${h} h ${m} min` : `${h} h`;
}
/** Free-text estimate → minutes: "20", "20m", "20 min", "1h", "1h30", "1.5h", "1:30". */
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

/** Two-letter initials from a name, else from the email's local part. */
export function initials(name?: string | null, email?: string | null): string {
  const n = (name ?? '').trim();
  if (n) {
    const parts = n.split(/\s+/).filter(Boolean);
    const s = parts.length >= 2 ? parts[0][0] + parts[parts.length - 1][0] : n.slice(0, 2);
    return s.toUpperCase();
  }
  const e = (email ?? '').trim();
  if (e) {
    const local = e.split('@')[0];
    const bits = local.split(/[._-]+/).filter(Boolean);
    const s = bits.length >= 2 ? bits[0][0] + bits[1][0] : local.slice(0, 2);
    return s.toUpperCase();
  }
  return '?';
}
