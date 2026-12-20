/**
 * Returns priority visual style based on a 0-100 score.
 * Full-opacity hue spectrum from red (high) to green (low).
 */

interface PriorityStyle {
  borderColor: string;   // hsl() string for the left border (always full opacity)
  badgeColor: string;    // same hsl() for badge bg
  textColor: string;     // badge text color
}

// Color stops: [minScore, maxScore, h, s, l] — all render at opacity 1.0
const COLOR_STOPS: [number, number, number, number, number][] = [
  [95, 100, 0, 78, 48],
  [90, 94, 4, 75, 50],
  [85, 89, 10, 72, 52],
  [80, 84, 18, 75, 52],
  [75, 79, 25, 78, 50],
  [70, 74, 32, 80, 48],
  [65, 69, 38, 82, 48],
  [60, 64, 46, 75, 46],
  [55, 59, 56, 65, 43],
  [50, 54, 68, 55, 42],
  [45, 49, 82, 48, 42],
  [40, 44, 98, 44, 42],
  [35, 39, 118, 40, 42],
  [30, 34, 132, 42, 42],
  [25, 29, 142, 44, 40],
  [20, 24, 148, 46, 40],
  [15, 19, 152, 44, 42],
  [10, 14, 155, 40, 44],
  [0, 9, 158, 36, 46],
];

function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

function interpolateFromStops(
  stops: [number, number, number, number, number][],
  score: number,
  valueIndices: number[]
): number[] {
  for (let i = 0; i < stops.length; i++) {
    const min = stops[i][0];
    const max = stops[i][1];
    if (score >= min && score <= max) {
      const t = max === min ? 0.5 : (score - min) / (max - min);
      if (i > 0) {
        return valueIndices.map(vi => lerp(stops[i][vi], stops[i - 1][vi], t));
      }
      return valueIndices.map(vi => stops[i][vi]);
    }
  }
  const last = stops[stops.length - 1];
  return valueIndices.map(vi => last[vi]);
}

export function getPriorityStyle(score: number): PriorityStyle {
  const s = Math.max(0, Math.min(100, score));

  const [h, sat, l] = interpolateFromStops(COLOR_STOPS, s, [2, 3, 4]);

  const color = `hsl(${Math.round(h)}, ${Math.round(sat)}%, ${Math.round(l)}%)`;
  const textColor = s <= 50 ? 'hsl(var(--foreground))' : 'white';

  return { borderColor: color, badgeColor: color, textColor };
}
