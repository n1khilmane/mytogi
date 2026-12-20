/**
 * UI v4 tokens (spec: "Togi Dashboard v4", Oct 15 review). Inline-style values on purpose,
 * same convention as components/commitment/v14.ts.
 */
export const T = {
  brand: '#664de6',
  brandSoft: '#f3f0ff',
  rowSelected: '#faf9ff',
  selectedBorder: '#c4b5fd',
  me: '#4560ed',
  navy: '#0f1729',
  text2: '#6b7280',
  muted: '#9ca3af',
  icon: '#717a8a',
  border: '#e5e7eb',
  hairline: '#f3f4f6',
  rowHover: '#f9fafb',
  track: '#e9ebef',
  page: '#f3f4f5',
  done: '#22c55e',
  red: '#e11d48',
  amberText: '#b45309',
  amberBg: '#fef3c7',
} as const;

export const SHADOW_XS = '0 1px 2px rgba(15,23,41,.05)';
export const SHADOW_HOVER = '0 2px 6px rgba(15,23,41,.08)';
export const ROW_H = 44;
export const RADIUS = 8;

/** Jordan's commercial architecture — the 7 domains shown as the row's area badge. */
export const DOMAINS: Record<string, { code: string; color: string; short: string }> = {
  'Opportunity Creation': { code: 'OP', color: '#f0b429', short: 'Opp. creation' },
  'Opportunity Conversion': { code: 'OC', color: '#2474f5', short: 'Conversion' },
  'Customer Success and Expansion': { code: 'CS', color: '#22c55e', short: 'Customer success' },
  'Channel and Partnerships': { code: 'CP', color: '#db2777', short: 'Partnerships' },
  'Product Commercialization': { code: 'PC', color: '#8b5cf6', short: 'Product comm.' },
  'Commercial Operations': { code: 'CO', color: '#6b7280', short: 'Comm. ops' },
  People: { code: 'PE', color: '#0ea5e9', short: 'People' },
};
export const DOMAIN_NAMES = Object.keys(DOMAINS);

/** Unknown/legacy area values keep a neutral badge built from their first letters. */
export function domainOf(area?: string | null): { code: string; color: string; short: string } | null {
  if (!area) return null;
  return DOMAINS[area] ?? { code: area.slice(0, 2).toUpperCase(), color: '#9ca3af', short: area };
}
