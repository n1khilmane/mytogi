/**
 * chrome.storage.local wrapper for Togi token management
 */

import type { ReplyTrackingEntry } from './api';

const TOKEN_KEY = 'togi_token';
// Extension session refresh token (backend app/sessions.py). Extension-only storage; renews
// the short-lived access token in TOKEN_KEY. Never sent anywhere but POST /api/auth/refresh.
const REFRESH_KEY = 'togi_refresh';
const API_URL_KEY = 'togi_api_url';
const IDENTITY_CONFIRMED_KEY = 'togi_identity_confirmed';
const COMMITTED_THREADS_KEY = 'togi_committed_threads';
const REPLY_TRACKING_KEY = 'togi_reply_tracking';
const DASHBOARD_URL_KEY = 'togi_dashboard_url';
const THREAD_CONTEXT_KEY = 'togi_thread_context_enabled';
const UI_V14_KEY = 'togi_ui_v14';
// Baked in by build.mjs (__TOGI_API_URL__): prod host in store builds, TOGI_API_URL env overrides.
export const DEFAULT_API_URL = __TOGI_API_URL__;
const DEFAULT_DASHBOARD_URL = 'https://app.togi.example';
const COMMITTED_THREAD_TTL_MS = 24 * 60 * 60 * 1000; // 24 h

// Module-memory cache for the two values read on EVERY api.ts call — avoids
// two chrome.storage IPC round-trips per request. `undefined` = not cached;
// the onChanged listener invalidates on external writes (popup connect/
// disconnect), so all contexts stay correct.
let cachedToken: string | null | undefined;
let cachedApiUrl: string | undefined;
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'local') return;
  if (TOKEN_KEY in changes) cachedToken = undefined;
  if (API_URL_KEY in changes) cachedApiUrl = undefined;
});

// Store builds are pinned to DEFAULT_API_URL: a persisted togi_api_url (older
// version, shared-ID dev install) must never send fetches outside host_permissions.
// Dev builds (TOGI_DEV=1) honour the popup's Backend URL field.
export const resolveApiUrl = (stored?: string | null): string =>
  __TOGI_DEV__ && stored ? stored : DEFAULT_API_URL;

export const storage = {
  getToken: async (): Promise<string | null> => {
    if (cachedToken === undefined) {
      const r = await chrome.storage.local.get(TOKEN_KEY);
      cachedToken = (r[TOKEN_KEY] as string | undefined) ?? null;
    }
    return cachedToken;
  },

  setToken: (token: string): Promise<void> =>
    chrome.storage.local.set({ [TOKEN_KEY]: token }),

  /** Store a signed-in session: short access token + its refresh token. */
  setSession: (token: string, refreshToken: string): Promise<void> =>
    chrome.storage.local.set({ [TOKEN_KEY]: token, [REFRESH_KEY]: refreshToken }),

  getRefreshToken: (): Promise<string | null> =>
    chrome.storage.local.get(REFRESH_KEY).then((r) => (r[REFRESH_KEY] as string | undefined) ?? null),

  clearToken: (): Promise<void> =>
    chrome.storage.local.remove([TOKEN_KEY, REFRESH_KEY, IDENTITY_CONFIRMED_KEY]),

  getApiUrl: async (): Promise<string> => {
    if (cachedApiUrl === undefined) {
      const r = await chrome.storage.local.get(API_URL_KEY);
      cachedApiUrl = resolveApiUrl(r[API_URL_KEY] as string | undefined);
    }
    return cachedApiUrl;
  },

  setApiUrl: (url: string): Promise<void> =>
    chrome.storage.local.set({ [API_URL_KEY]: url }),

  // Dashboard link target. No UI — override for dev via the service-worker
  // console: chrome.storage.local.set({ togi_dashboard_url: 'https://...' })
  getDashboardUrl: (): Promise<string> =>
    chrome.storage.local.get(DASHBOARD_URL_KEY).then((r) => r[DASHBOARD_URL_KEY] ?? DEFAULT_DASHBOARD_URL),

  // Rollout 05 P3 client flag: thread opens use the combined GET /thread-context
  // instead of 4 GETs. Default ON (endpoint deployed with the rollout-05
  // merges); any non-401 failure still falls back to the 4-call path per load.
  // Opt out via the service-worker console:
  //   chrome.storage.local.set({ togi_thread_context_enabled: false })
  getThreadContextEnabled: (): Promise<boolean> =>
    chrome.storage.local.get(THREAD_CONTEXT_KEY).then((r) => r[THREAD_CONTEXT_KEY] !== false),

  // Rollout 06 client flag: render the v14 cards (CommitmentCard) instead of the
  // legacy SuggestionCard / WaitingOnCard. Default OFF until the backend fields land
  // Rollout 06 v14 cards — on by default; kill switch from the service-worker
  // console: chrome.storage.local.set({ togi_ui_v14: false })
  getUiV14Enabled: (): Promise<boolean> =>
    chrome.storage.local.get(UI_V14_KEY).then((r) => r[UI_V14_KEY] !== false),

  // v2.2 detection fixes — one-time identity confirmation flag
  getIdentityConfirmed: (): Promise<boolean> =>
    chrome.storage.local.get(IDENTITY_CONFIRMED_KEY).then((r) => Boolean(r[IDENTITY_CONFIRMED_KEY])),

  setIdentityConfirmed: (value: boolean): Promise<void> =>
    chrome.storage.local.set({ [IDENTITY_CONFIRMED_KEY]: value }),
};

// ── Reply tracking helpers ────────────────────────────────────────────────────

function getCommittedThreads(): Promise<Record<string, number>> {
  return chrome.storage.local
    .get(COMMITTED_THREADS_KEY)
    .then((r) => (r[COMMITTED_THREADS_KEY] as Record<string, number>) ?? {});
}

export function markCommittedThread(threadId: string): Promise<void> {
  return getCommittedThreads().then((threads) => {
    const now = Date.now();
    threads[threadId] = now;
    // Prune entries older than 24 h
    for (const key of Object.keys(threads)) {
      if (now - threads[key] > COMMITTED_THREAD_TTL_MS) delete threads[key];
    }
    return chrome.storage.local.set({ [COMMITTED_THREADS_KEY]: threads });
  });
}

export function getReplyTracking(): Promise<ReplyTrackingEntry[]> {
  return chrome.storage.local
    .get(REPLY_TRACKING_KEY)
    .then((r) => (r[REPLY_TRACKING_KEY] as ReplyTrackingEntry[]) ?? []);
}

export function setReplyTracking(entries: ReplyTrackingEntry[]): Promise<void> {
  return chrome.storage.local.set({ [REPLY_TRACKING_KEY]: entries });
}

// Agent chat history (ChatPanel) is kept at most 30 days (SEC-6 retention window).
const CHAT_SESSION_PREFIX = 'togi_chat_session_';
export const CHAT_RETENTION_MS = 30 * 24 * 60 * 60 * 1000;

export const chatSessionKey = (messageId: string): string => `${CHAT_SESSION_PREFIX}${messageId}`;

interface StoredChatSession {
  savedAt?: number;
}

/** Remove every stored chat session older than the retention window. Sessions saved
 *  before `savedAt` existed have no timestamp and are removed too. */
export async function pruneExpiredChatSessions(now: number = Date.now()): Promise<void> {
  const all = await chrome.storage.local.get(null);
  const expired = Object.keys(all).filter((k) => {
    if (!k.startsWith(CHAT_SESSION_PREFIX)) return false;
    const savedAt = (all[k] as StoredChatSession | undefined)?.savedAt;
    return typeof savedAt !== 'number' || now - savedAt > CHAT_RETENTION_MS;
  });
  if (expired.length > 0) await chrome.storage.local.remove(expired);
}
