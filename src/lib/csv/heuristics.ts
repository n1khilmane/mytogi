import type { TogiField } from './presets';

const FIELD_KEYWORDS: Record<TogiField, string[]> = {
  title: ['title', 'name', 'task', 'subject', 'item', 'summary', 'content', 'what', 'todo'],
  description: ['description', 'details', 'body', 'why', 'context', 'about', 'note'],
  dueDate: ['due', 'deadline', 'date', 'target', 'end', 'complete by', 'when', 'until'],
  priority: ['priority', 'importance', 'urgency', 'level'],
  status: ['status', 'state', 'progress', 'done', 'stage', 'column'],
  notes: ['notes', 'comments', 'memo', 'additional', 'extra'],
};

/**
 * Score a CSV column header against each Togi field keyword list.
 * Returns the best-matching field or null if no field scores above threshold.
 */
function scoreColumn(header: string): { field: TogiField; score: number } | null {
  const h = header.toLowerCase().trim();
  if (!h) return null;
  let best: { field: TogiField; score: number } | null = null;
  for (const [field, keywords] of Object.entries(FIELD_KEYWORDS) as [TogiField, string[]][]) {
    let score = 0;
    for (const kw of keywords) {
      if (h === kw) score += 10;
      else if (h.includes(kw)) score += 4;
      else if (kw.includes(h) && h.length >= 3) score += 2;
    }
    if (score > 0 && (!best || score > best.score)) {
      best = { field, score };
    }
  }
  return best;
}

/**
 * Infer a full column-to-field mapping from headers by keyword matching.
 * Each Togi field gets the highest-scoring header (if any).
 */
export function inferMappingFromHeaders(headers: string[]): Partial<Record<TogiField, string>> {
  const fieldBest: Partial<Record<TogiField, { header: string; score: number }>> = {};
  for (const header of headers) {
    const match = scoreColumn(header);
    if (!match) continue;
    const current = fieldBest[match.field];
    if (!current || match.score > current.score) {
      fieldBest[match.field] = { header, score: match.score };
    }
  }
  const out: Partial<Record<TogiField, string>> = {};
  for (const [field, best] of Object.entries(fieldBest) as [TogiField, { header: string; score: number }][]) {
    out[field] = best.header;
  }
  return out;
}
