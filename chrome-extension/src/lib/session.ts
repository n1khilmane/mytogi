/**
 * Extension sign-in and session renewal (backend app/sessions.py, routes/auth.py).
 *
 * - signInWithGoogle(): chrome.identity.launchWebAuthFlow opens the backend's
 *   /api/auth/extension/start; Google identity only, account must already exist with Gmail
 *   connected. The result (access + refresh token) comes back in the redirect fragment.
 * - refreshSession(): on a 401, swap the stored refresh token for a fresh access token.
 *   Refresh tokens rotate, so one refresh at a time: content scripts ask the service worker,
 *   which runs the single in-flight request for every tab.
 */
import { storage } from './storage';

export const REFRESH_MESSAGE = 'REFRESH_SESSION';

const SIGN_IN_ERRORS: Record<string, string> = {
  signup_required: 'No Togi account with Gmail connected for this Google account. Sign up at app.togi.example first.',
  google_email_unverified: 'Your Google email is not verified.',
  google_failed: 'Google sign-in failed. Please try again.',
};

let inflight: Promise<string | null> | null = null;

/** Runs in the service worker only; every other context calls refreshSession(true). */
export function refreshSessionDirect(): Promise<string | null> {
  if (!inflight) {
    inflight = (async () => {
      const [refreshToken, apiUrl] = await Promise.all([storage.getRefreshToken(), storage.getApiUrl()]);
      if (!refreshToken) return null;
      try {
        const res = await fetch(`${apiUrl}/api/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refreshToken }),
          // A hung request would pin `inflight` and stall every tab's renewal behind it.
          signal: AbortSignal.timeout(15_000),
        });
        if (res.status === 401) {
          await storage.clearToken(); // session revoked or idle-expired: sign in again
          return null;
        }
        if (!res.ok) return null;
        const data = (await res.json()) as { token: string; refreshToken?: string };
        // The server always returns a refresh token here, including when it re-issues one after
        // we lost an earlier response (service worker killed mid-renewal), so a retry never
        // leaves us holding a rotated-out token. No refreshToken (old server) = keep the stored one.
        if (data.refreshToken) await storage.setSession(data.token, data.refreshToken);
        else await storage.setToken(data.token);
        return data.token;
      } catch {
        return null; // offline: keep the session, the next request retries
      }
    })().finally(() => {
      inflight = null;
    });
  }
  return inflight;
}

/** Renewal gave no token. Only a refused refresh (401) clears the stored session, so a refresh
 * token still being there means a transient failure (429, 5xx, timeout, offline): report 503 so
 * callers retry instead of showing signed-out. 401 = the session is really gone. */
export const RENEWAL_FAILED_BODY = 'Session renewal failed; retrying';
export async function renewalFailedStatus(): Promise<401 | 503> {
  return (await storage.getRefreshToken()) ? 503 : 401;
}

/** From any context. Content scripts, the popup and the sidebar delegate to the service worker
 * so one request at a time ever uses the refresh token (it rotates), and a popup closed
 * mid-renewal cannot lose the new token. Only the service worker itself passes false. */
export function refreshSession(viaServiceWorker: boolean): Promise<string | null> {
  if (!viaServiceWorker) return refreshSessionDirect();
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendMessage({ type: REFRESH_MESSAGE }, (token: string | null) => {
        resolve(chrome.runtime.lastError ? null : token ?? null);
      });
    } catch {
      resolve(null);
    }
  });
}

export async function signInWithGoogle(): Promise<void> {
  const apiUrl = await storage.getApiUrl();
  const start = `${apiUrl}/api/auth/extension/start?redirect_uri=${encodeURIComponent(chrome.identity.getRedirectURL())}`;
  const result = await chrome.identity.launchWebAuthFlow({ url: start, interactive: true });
  const fragment = new URLSearchParams(new URL(result ?? '').hash.slice(1));
  const error = fragment.get('error');
  if (error) throw new Error(SIGN_IN_ERRORS[error] ?? 'Sign-in failed. Please try again.');
  const token = fragment.get('token');
  const refreshToken = fragment.get('refreshToken');
  if (!token || !refreshToken) throw new Error('Sign-in failed. Please try again.');
  await storage.setSession(token, refreshToken);
}

/** Revoke this extension session server-side (best effort), then forget it locally. Sends
 * the refresh token, so it revokes even when the access token has already expired. */
export async function signOut(): Promise<void> {
  const [refreshToken, apiUrl] = await Promise.all([storage.getRefreshToken(), storage.getApiUrl()]);
  if (refreshToken) {
    await fetch(`${apiUrl}/api/auth/logout`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refreshToken }),
    }).catch(() => {});
  }
  await storage.clearToken();
}
