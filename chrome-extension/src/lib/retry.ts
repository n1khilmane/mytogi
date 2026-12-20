/** Parse a Retry-After header — delta-seconds ("2") or HTTP-date — into a
 *  delay in ms, clamped to [0, capMs]. null when absent or unparseable. */
export function retryAfterMs(header: string | null, capMs = 10_000): number | null {
  if (!header) return null;
  const secs = Number(header);
  if (Number.isFinite(secs)) return Math.min(Math.max(secs, 0) * 1000, capMs);
  const date = Date.parse(header);
  if (Number.isNaN(date)) return null;
  return Math.min(Math.max(date - Date.now(), 0), capMs);
}
