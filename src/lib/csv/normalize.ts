import { parse, parseISO, isValid } from 'date-fns';
import type { TogiField } from './presets';

const DATE_FORMATS = [
  'yyyy-MM-dd',
  'yyyy/MM/dd',
  'MM/dd/yyyy',
  'dd/MM/yyyy',
  'MM-dd-yyyy',
  'dd-MM-yyyy',
  'MMM d, yyyy',
  'MMM d yyyy',
  'd MMM yyyy',
  'yyyy-MM-dd HH:mm',
  'yyyy-MM-dd HH:mm:ss',
  "yyyy-MM-dd'T'HH:mm:ss",
];

function normalizeDate(raw: string | undefined | null): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;

  const iso = parseISO(trimmed);
  if (isValid(iso)) return iso.toISOString();

  for (const fmt of DATE_FORMATS) {
    const d = parse(trimmed, fmt, new Date());
    if (isValid(d)) return d.toISOString();
  }

  const fallback = new Date(trimmed);
  if (isValid(fallback)) return fallback.toISOString();

  return null;
}

function normalizePriority(raw: string | undefined | null): number {
  if (raw === undefined || raw === null) return 50;
  const trimmed = String(raw).trim();
  if (!trimmed) return 50;

  const lower = trimmed.toLowerCase();
  if (/^(urgent|critical|highest|p0|p1)$/.test(lower)) return 95;
  if (/^(high|important|p2)$/.test(lower)) return 75;
  if (/^(medium|normal|med|p3)$/.test(lower)) return 50;
  if (/^(low|lowest|p4|none)$/.test(lower)) return 20;

  const num = Number(trimmed);
  if (Number.isFinite(num)) {
    if (num <= 5 && num >= 1) return Math.round(num * 20);
    return Math.max(0, Math.min(100, Math.round(num)));
  }

  return 50;
}

export type NormalizedStatus = 'not-categorized' | 'needs-attention' | 'pending' | 'scheduled' | 'completed';

function normalizeStatus(raw: string | undefined | null): NormalizedStatus {
  if (!raw) return 'not-categorized';
  const lower = String(raw).trim().toLowerCase();
  if (!lower) return 'not-categorized';
  if (/(done|complete|completed|closed|finished|resolved|✓|x)/.test(lower)) return 'completed';
  if (/(in progress|doing|active|working|started)/.test(lower)) return 'needs-attention';
  if (/(pending|waiting|blocked|on hold|paused)/.test(lower)) return 'pending';
  if (/(scheduled|planned)/.test(lower)) return 'scheduled';
  return 'not-categorized';
}

function normalizeString(raw: string | undefined | null, maxLen = 2000): string | null {
  if (!raw) return null;
  const trimmed = String(raw).trim();
  if (!trimmed) return null;
  return trimmed.slice(0, maxLen);
}

export interface NormalizedRow {
  title: string | null;
  description: string | null;
  dueDate: string | null;
  priority: number;
  status: NormalizedStatus;
  notes: string | null;
}

export function normalizeRow(
  row: Record<string, string>,
  mapping: Partial<Record<TogiField, string>>
): NormalizedRow {
  const pick = (field: TogiField): string | undefined => {
    const col = mapping[field];
    if (!col) return undefined;
    return row[col];
  };

  return {
    title: normalizeString(pick('title'), 500),
    description: normalizeString(pick('description')),
    dueDate: normalizeDate(pick('dueDate')),
    priority: normalizePriority(pick('priority')),
    status: normalizeStatus(pick('status')),
    notes: normalizeString(pick('notes')),
  };
}
