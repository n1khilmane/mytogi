import { BlockerInfo } from '@/types/task';

/**
 * Parse a free-text blocker string to extract person name and initials.
 * Simple heuristic: look for capitalized words that look like names.
 */
export function parseBlockerText(text: string): Partial<BlockerInfo> {
  const result: Partial<BlockerInfo> = { text };

  // Common patterns: "X from Y", "waiting on X", "approval from X"
  const fromMatch = text.match(/(?:from|on|for)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)/);
  if (fromMatch) {
    result.personName = fromMatch[1];
    result.personInitials = getInitials(fromMatch[1]);
    return result;
  }

  // Fallback: find any capitalized multi-word name
  const nameMatch = text.match(/([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)/);
  if (nameMatch) {
    result.personName = nameMatch[1];
    result.personInitials = getInitials(nameMatch[1]);
    return result;
  }

  // Single capitalized word that's not a common English word
  const commonWords = new Set(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December', 'The', 'This', 'That', 'What', 'When', 'Where', 'Who', 'Why', 'How']);
  const singleNameMatch = text.match(/(?:from|on|for|with)\s+([A-Z][a-z]{2,})/);
  if (singleNameMatch && !commonWords.has(singleNameMatch[1])) {
    result.personName = singleNameMatch[1];
    result.personInitials = singleNameMatch[1].charAt(0).toUpperCase();
    return result;
  }

  return result;
}

function getInitials(name: string): string {
  return name
    .split(/\s+/)
    .map(w => w.charAt(0).toUpperCase())
    .slice(0, 2)
    .join('');
}

/** Deterministic color from a name string */
const AVATAR_COLORS = [
  '215 25% 47%',   // slate blue
  '220 15% 50%',   // warm gray
  '175 35% 42%',   // soft teal
  '12 50% 55%',    // muted coral
  '152 35% 45%',   // sage green
  '270 30% 50%',   // dusty purple
  '200 40% 48%',   // steel blue
  '30 45% 48%',    // warm bronze
  '190 30% 45%',   // ocean
  '340 30% 50%',   // mauve
];

export function getAvatarColor(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
}

/** Format time-in-pending duration */
export function formatPendingDuration(since: Date): string {
  const now = new Date();
  const diffMs = now.getTime() - since.getTime();
  const hours = Math.floor(diffMs / (1000 * 60 * 60));
  const days = Math.floor(hours / 24);
  const weeks = Math.floor(days / 7);

  if (weeks > 0) return `${weeks} week${weeks > 1 ? 's' : ''}`;
  if (days > 0) return `${days} day${days > 1 ? 's' : ''}`;
  if (hours > 0) return `${hours} hour${hours > 1 ? 's' : ''}`;
  return 'just now';
}

/** Get HSL color for pending duration escalation */
export function getPendingDurationColor(since: Date): string {
  const days = (Date.now() - since.getTime()) / (1000 * 60 * 60 * 24);
  if (days >= 6) return '0 72% 55%';      // soft red
  if (days >= 3) return '45 85% 48%';     // warm amber
  return '220 15% 60%';                    // muted gray
}

/** Get opacity for pending duration escalation */
export function getPendingDurationOpacity(since: Date): number {
  const days = (Date.now() - since.getTime()) / (1000 * 60 * 60 * 24);
  if (days >= 6) return 0.7;
  if (days >= 3) return 0.85;
  return 0.6;
}
