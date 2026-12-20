/**
 * Normalize a Gmail thread id to the backend hex format.
 *
 * InboxSDK hands us a DECIMAL id (sometimes prefixed, e.g. "thread-f:177…"); the
 * backend stores/returns the Gmail HEX id. Mirrors the backend's
 * _normalize_message_id: strip any prefix before the first ':', then decimal → hex.
 * MUST use BigInt — Gmail ids are 18–19 digits, so Number() silently corrupts them
 * (>2^53) and the hex never matches the backend's.
 */
export function normalizeThreadId(id: string): string {
  if (!id) return id;
  const part = id.includes(':') ? id.slice(id.indexOf(':') + 1) : id;
  if (/^\d+$/.test(part)) {
    try { return BigInt(part).toString(16); } catch { /* fall through */ }
  }
  return part.toLowerCase();
}
