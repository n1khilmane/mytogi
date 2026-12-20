/**
 * Guards for the service worker's FETCH / FETCH_STREAM proxy (SEC-19).
 *
 * The proxy attaches no credentials itself, but callers pass an Authorization header, and the
 * worker's fetch ignores CORS. So it must only reach our API, and only for our own extension.
 */

/** True if `url` is the API base itself or a path/query under it (not a lookalike host). */
export function isAllowedProxyUrl(url: unknown, apiUrl: string): boolean {
  if (typeof url !== 'string') return false;
  const base = apiUrl.replace(/\/+$/, '');
  if (!url.startsWith(base)) return false;
  // "https://api.x.com.evil.com" and "https://api.x.com@evil.com" share the prefix: require a boundary.
  const next = url.charAt(base.length);
  if (next !== '' && next !== '/' && next !== '?' && next !== '#') return false;
  try {
    return new URL(url).origin === new URL(base).origin;
  } catch {
    return false;
  }
}

/** True if the message/port came from this extension's own contexts (content scripts, popup, SW). */
export function isOwnSender(sender: { id?: string } | undefined): boolean {
  return !!sender && sender.id === chrome.runtime.id;
}
