import { Priority } from '@/types/task';

/**
 * Returns an HSL color string for a priority value (0-100).
 * 0 = green (hue ~142), 100 = red (hue ~0).
 * Interpolates through the spectrum: green → yellow-green → yellow → orange → red.
 */
export function getPriorityColor(priority: Priority): string {
  const clamped = Math.max(0, Math.min(100, priority));
  // Map 0-100 to hue 142 (green) down to 0 (red)
  const hue = Math.round(142 * (1 - clamped / 100));
  const saturation = 65 + Math.round(15 * (clamped / 100)); // 65-80%
  const lightness = 45 + Math.round(5 * Math.sin((clamped / 100) * Math.PI)); // slight arc 45-50%
  return `${hue} ${saturation}% ${lightness}%`;
}

/**
 * Returns a human-readable label for a priority value.
 */
export function getPriorityLabel(priority: Priority): string {
  if (priority >= 75) return 'Critical';
  if (priority >= 40) return 'Medium';
  return 'Low';
}
