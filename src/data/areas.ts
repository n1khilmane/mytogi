/** Default seed areas — user-configurable in Settings later (min 3, max 7). */
export const DEFAULT_AREAS = [
  'Deals',
  'Travel',
  'Logistics',
  'Marketing',
  'Internal',
] as const;

/** Pastel brand colors per area for task-card area pills. */
const AREA_COLORS: Record<string, string> = {
  Deals:              '#7FB3E5', // soft blue
  Travel:             '#F2B68A', // soft orange
  Logistics:          '#7FCFC8', // soft teal
  'Logistics & Ops':  '#7FCFC8',
  Marketing:          '#E89BB8', // soft pink
  Internal:           '#B0B7C3', // soft gray
};

export function getAreaColor(area: string | undefined): string {
  if (!area) return '#CBD5E1';
  return AREA_COLORS[area] ?? '#CBD5E1';
}
