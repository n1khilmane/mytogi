/**
 * Session renewal (backend app/sessions.py). Access tokens live ~15 minutes; the refresh
 * token is an HttpOnly cookie the page never sees. On a 401, callers ask for a fresh access
 * token once.
 *
 * The cookie rotates on every use, so renewals are serialized across tabs (Web Locks) and,
 * if another tab already renewed while this one waited, its token is reused.
 *
 * Resolves null only when the session is really gone (refresh answered 401). A 429, 5xx or
 * network error rejects instead, so callers do not log the user out over a blip.
 */
const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:3001';

let inflight: Promise<string | null> | null = null;

async function refreshOnce(tokenBefore: string | null): Promise<string | null> {
  const current = localStorage.getItem('auth_token');
  if (current && current !== tokenBefore) return current; // another tab just renewed
  const r = await fetch(`${API_BASE_URL}/api/auth/refresh`, { method: 'POST', credentials: 'include' });
  if (r.status === 401) return null;
  if (!r.ok) throw new Error(`session refresh failed: ${r.status}`);
  const { token } = (await r.json()) as { token: string };
  localStorage.setItem('auth_token', token);
  return token;
}

export function refreshAccessToken(): Promise<string | null> {
  if (!inflight) {
    const before = localStorage.getItem('auth_token');
    const run = () => refreshOnce(before);
    inflight = (navigator.locks ? navigator.locks.request('togi-refresh', run) : run()).finally(() => {
      inflight = null;
    });
  }
  return inflight;
}
