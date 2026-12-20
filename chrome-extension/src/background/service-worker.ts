/**
 * Background service worker.
 *
 * Service workers make requests from the extension origin (chrome-extension://)
 * with host_permissions — no CORS restrictions apply.
 * Content scripts make requests from the page origin (mail.google.com) and ARE
 * blocked by CORS. So all API calls from the content script are proxied here.
 */

// InboxSDK background helper — handles `inboxsdk__injectPageWorld` by injecting
// pageWorld.js into Gmail's MAIN world via chrome.scripting (needs the
// "scripting" permission). Side-effect import: registers its own onMessage
// listener, which coexists with the FETCH/OPEN_TOGI listener below.
import '@inboxsdk/core/background';

import type { ReplyTrackingEntry } from '../lib/api';
import { retryAfterMs } from '../lib/retry';
import { storage, resolveApiUrl, pruneExpiredChatSessions } from '../lib/storage';
import { REFRESH_MESSAGE, RENEWAL_FAILED_BODY, refreshSessionDirect, renewalFailedStatus } from '../lib/session';
import { isAllowedProxyUrl, isOwnSender } from '../lib/proxyGuard';

const TOKEN_KEY = 'togi_token';
const API_URL_KEY = 'togi_api_url';
const REPLY_TRACKING_KEY = 'togi_reply_tracking';
const POLL_ALARM = 'togi-reply-poll';
const PENDING_ACTIONS_ALARM = 'togi-pending-actions';
const ENTRY_TTL_MS = 5 * 60 * 1000; // 5 min

interface FetchMessage {
  type: 'FETCH';
  url: string;
  method?: string;
  headers?: Record<string, string>;
  body?: string;
}

interface FetchResponse {
  ok: boolean;
  status: number;
  body: string;
}

async function getStorageValues(): Promise<{ token: string | null; baseUrl: string }> {
  const r = await chrome.storage.local.get([TOKEN_KEY, API_URL_KEY]);
  return {
    token: (r[TOKEN_KEY] as string | undefined) ?? null,
    baseUrl: resolveApiUrl(r[API_URL_KEY] as string | undefined),
  };
}

async function readTracking(): Promise<ReplyTrackingEntry[]> {
  const r = await chrome.storage.local.get(REPLY_TRACKING_KEY);
  return (r[REPLY_TRACKING_KEY] as ReplyTrackingEntry[]) ?? [];
}

async function writeTracking(entries: ReplyTrackingEntry[]): Promise<void> {
  await chrome.storage.local.set({ [REPLY_TRACKING_KEY]: entries });
}

function updateBadge(entries: ReplyTrackingEntry[]) {
  const readyCount = entries.filter((e) => e.status === 'ready').length;
  chrome.action.setBadgeText({ text: readyCount > 0 ? String(readyCount) : '' });
  chrome.action.setBadgeBackgroundColor({ color: '#7C5CFC' });
}

/**
 * Transient-error policy for every proxied/background request: one retry on
 * 429/503, honoring Retry-After (capped at 10 s, default 1 s). Lives here so
 * ALL content-script traffic (proxied through FETCH below) gets it in one
 * place; api.ts applies the same policy on its direct-fetch path.
 */
async function fetchWithRetry(url: string, init?: RequestInit): Promise<Response> {
  let res = await fetch(url, init);
  // Expired access token: renew the session once (lib/session.ts) and replay.
  const headers = init?.headers as Record<string, string> | undefined;
  if (res.status === 401 && headers?.Authorization) {
    const fresh = await refreshSessionDirect();
    if (!fresh) {
      if ((await renewalFailedStatus()) === 401) return res;
      return new Response(RENEWAL_FAILED_BODY, { status: 503 });
    }
    init = { ...init, headers: { ...headers, Authorization: `Bearer ${fresh}` } };
    res = await fetch(url, init);
  }
  if (res.status !== 429 && res.status !== 503) return res;
  const delayMs = retryAfterMs(res.headers.get('Retry-After')) ?? 1000;
  await new Promise((resolve) => setTimeout(resolve, delayMs));
  return fetch(url, init);
}

/**
 * Single owner of GET /api/gmail/pending-actions. Polls (alarm) or refreshes
 * on demand (REFRESH_PENDING_ACTIONS from the sidebar), updates the badge,
 * and broadcasts the result to every Gmail tab — one in-flight request,
 * badge and feed always consistent.
 */
let pendingActionsInFlight: Promise<unknown[] | null> | null = null;

function broadcastPendingActions(threads: unknown[]): void {
  chrome.tabs.query(GMAIL_TAB_QUERY).then((tabs) => {
    for (const tab of tabs) {
      if (tab.id !== undefined) {
        chrome.tabs.sendMessage(tab.id, { type: 'PENDING_ACTIONS', threads }).catch(() => {
          // Tab without our content script (e.g. still loading) — ignore.
        });
      }
    }
  });
}

async function pollPendingActions(): Promise<unknown[] | null> {
  if (pendingActionsInFlight) return pendingActionsInFlight;
  pendingActionsInFlight = (async () => {
    const { token, baseUrl } = await getStorageValues();
    if (!token) return null;
    try {
      const res = await fetchWithRetry(`${baseUrl}/api/gmail/pending-actions`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) return null;
      const data = await res.json() as { threads?: unknown[] };
      const threads = Array.isArray(data.threads) ? data.threads : [];
      chrome.action.setBadgeText({ text: threads.length > 0 ? String(threads.length) : '' });
      chrome.action.setBadgeBackgroundColor({ color: '#7C5CFC' });
      broadcastPendingActions(threads);
      return threads;
    } catch {
      // Non-fatal — badge/feed stay as-is.
      return null;
    }
  })();
  try {
    return await pendingActionsInFlight;
  } finally {
    pendingActionsInFlight = null;
  }
}

async function pollReplyTracking(): Promise<void> {
  const { token, baseUrl } = await getStorageValues();
  if (!token) return;

  const entries = await readTracking();
  const now = Date.now();
  let changed = false;

  const updated: ReplyTrackingEntry[] = [];
  for (const entry of entries) {
    // Prune dismissed entries entirely.
    if (entry.status === 'dismissed') {
      changed = true;
      continue;
    }
    // Terminal entries (ready / empty) are kept and shown — never re-polled.
    if (entry.status !== 'processing') {
      updated.push(entry);
      continue;
    }
    // Processing entry that exceeded the give-up window → drop.
    if (now - entry.since >= ENTRY_TTL_MS) {
      changed = true;
      continue;
    }

    try {
      const res = await fetchWithRetry(
        `${baseUrl}/api/gmail/reply-followup?threadId=${encodeURIComponent(entry.threadId)}&since=${new Date(entry.since).toISOString()}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (res.ok) {
        const data = await res.json() as {
          processed?: boolean;
          confirmPrompts?: unknown[];
          autoCompleted?: unknown[];
          counterparty?: unknown[];
        };
        const confirmPrompts = Array.isArray(data.confirmPrompts) ? data.confirmPrompts : [];
        const autoCompleted = Array.isArray(data.autoCompleted) ? data.autoCompleted : [];
        const counterparty = Array.isArray(data.counterparty) ? data.counterparty : [];
        const processed = Boolean(data.processed);
        const hasResults =
          confirmPrompts.length > 0 || autoCompleted.length > 0 || counterparty.length > 0;
        // ready = something to act on; empty = reply scanned, nothing found; else keep waiting.
        const newStatus: ReplyTrackingEntry['status'] = hasResults
          ? 'ready'
          : processed
            ? 'empty'
            : 'processing';
        updated.push({
          ...entry,
          confirmPrompts: confirmPrompts as ReplyTrackingEntry['confirmPrompts'],
          autoCompleted: autoCompleted as ReplyTrackingEntry['autoCompleted'],
          counterparty: counterparty as ReplyTrackingEntry['counterparty'],
          processed,
          lastPolledAt: now,
          status: newStatus,
        });
        if (newStatus !== entry.status) changed = true;
      } else {
        updated.push({ ...entry, lastPolledAt: now });
      }
    } catch {
      updated.push({ ...entry, lastPolledAt: now });
    }
  }

  if (changed || updated.length !== entries.length) {
    await writeTracking(updated);
  }

  updateBadge(updated);

  // Stop polling once nothing is still 'processing'. Keep any 'ready'/'empty' entries
  // (and the badge) for the sidebar to render until the user acts/dismisses.
  const stillProcessing = updated.filter(
    (e) => e.status === 'processing' && now - e.since < ENTRY_TTL_MS,
  );
  if (stillProcessing.length === 0) {
    chrome.alarms.clear(POLL_ALARM);
  }
}

// Proxy fetch requests from content scripts (bypasses CORS)
chrome.runtime.onMessage.addListener(
  (message: FetchMessage | { type: string; threadId?: string; messageId?: string | null; ts?: number; task?: string }, sender, sendResponse) => {
    // SEC-19: only this extension's own contexts may drive the worker.
    if (!isOwnSender(sender)) return false;

    if (message.type === 'FETCH') {
      const msg = message as FetchMessage;
      // SEC-19: proxy only to our API; anything else is refused without a network call.
      storage.getApiUrl().then((apiUrl) => {
        if (!isAllowedProxyUrl(msg.url, apiUrl)) {
          sendResponse({ ok: false, status: 0, body: 'Blocked: URL not allowed' } satisfies FetchResponse);
          return;
        }
        fetchWithRetry(msg.url, {
          method: msg.method ?? 'GET',
          headers: msg.headers,
          body: msg.body,
          // The guard checked only this URL; never follow a redirect elsewhere with our token.
          redirect: 'error',
        })
          .then(async (res) => {
            const body = await res.text();
            sendResponse({ ok: res.ok, status: res.status, body } satisfies FetchResponse);
          })
          .catch((err: Error) => {
            sendResponse({ ok: false, status: 0, body: err.message } satisfies FetchResponse);
          });
      }).catch((err: Error) => {
        sendResponse({ ok: false, status: 0, body: String(err) } satisfies FetchResponse);
      });
      return true; // Keep message channel open for async response
    }

    if (message.type === REFRESH_MESSAGE) {
      // Content scripts renew through here: one in-flight refresh for every tab.
      refreshSessionDirect().then(sendResponse);
      return true;
    }

    if (message.type === 'PENDING_ACTIONS_PUSH') {
      // A thread-context response (rollout 05 P3) already carries the feed:
      // update the badge and rebroadcast so no extra pending-actions GET fires.
      const threads = (message as { type: string; threads?: unknown[] }).threads;
      if (Array.isArray(threads)) {
        chrome.action.setBadgeText({ text: threads.length > 0 ? String(threads.length) : '' });
        chrome.action.setBadgeBackgroundColor({ color: '#7C5CFC' });
        broadcastPendingActions(threads);
      }
    }

    if (message.type === 'REFRESH_PENDING_ACTIONS') {
      // Sidebar asks for a feed refresh after a mutation. Single-flight: a
      // concurrent alarm poll and N sidebar requests share one GET; everyone
      // gets the result via the broadcast AND this direct response.
      pollPendingActions().then((threads) => sendResponse({ threads }));
      return true;
    }

    if (message.type === 'OPEN_TOGI') {
      const taskId = (message as { type: string; task?: string }).task;
      storage.getDashboardUrl().then((base) => {
        const url = taskId ? `${base}/?task=${encodeURIComponent(taskId)}` : base;
        chrome.tabs.create({ url });
      });
    }

    if (message.type === 'INSTALL') {
      // No-op, handled by onInstalled below
    }

    if (message.type === 'REPLY_SENT') {
      const msg = message as { type: string; threadId: string; messageId: string | null; ts: number };
      (async () => {
        const entries = await readTracking();
        const existing = entries.findIndex((e) => e.threadId === msg.threadId);
        const newEntry: ReplyTrackingEntry = {
          threadId: msg.threadId,
          messageId: msg.messageId,
          since: msg.ts,
          status: 'processing',
          processed: false,
          confirmPrompts: [],
          autoCompleted: [],
          counterparty: [],
          lastPolledAt: 0,
        };
        if (existing >= 0) {
          entries[existing] = newEntry;
        } else {
          entries.push(newEntry);
        }
        await writeTracking(entries);
        // Start alarm (idempotent)
        chrome.alarms.create(POLL_ALARM, { periodInMinutes: 0.5 });
        // Immediate poll
        pollReplyTracking();
      })();
    }

    if (message.type === 'CLEAR_REPLY_BADGE') {
      chrome.action.setBadgeText({ text: '' });
    }
  }
);

// Alarm handler
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === POLL_ALARM) {
    pollReplyTracking();
  }
  if (alarm.name === PENDING_ACTIONS_ALARM) {
    pollPendingActions();
  }
});

// ── SSE streaming via persistent port ──────────────────────────────────────
// Content scripts can't stream SSE directly (CORS). They open a port,
// send the request params, and receive SSE events one-by-one.

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== 'stream') return;
  if (!isOwnSender(port.sender)) {
    port.disconnect();
    return;
  }

  port.onMessage.addListener(async (msg) => {
    if (msg.type !== 'FETCH_STREAM') return;

    try {
      if (!isAllowedProxyUrl(msg.url, await storage.getApiUrl())) {
        port.postMessage({ type: 'STREAM_ERROR', error: 'Blocked: URL not allowed' });
        return;
      }
      const send = (headers: Record<string, string> | undefined) =>
        fetch(msg.url, { method: msg.method ?? 'POST', headers, body: msg.body, redirect: 'error' });
      let res = await send(msg.headers);
      if (res.status === 401 && msg.headers?.Authorization) {
        const fresh = await refreshSessionDirect();
        if (fresh) res = await send({ ...msg.headers, Authorization: `Bearer ${fresh}` });
        else if ((await renewalFailedStatus()) === 503) res = new Response(RENEWAL_FAILED_BODY, { status: 503 });
      }

      if (!res.ok || !res.body) {
        const body = await res.text();
        port.postMessage({ type: 'STREAM_ERROR', error: `HTTP ${res.status}: ${body}` });
        return;
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop() ?? ''; // keep incomplete line in buffer

        let currentEvent = 'message';
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            currentEvent = line.slice(7).trim();
          } else if (line.startsWith('data: ')) {
            const data = line.slice(6);
            port.postMessage({ type: 'SSE_EVENT', event: currentEvent, data });
            currentEvent = 'message';
          }
          // blank line = event boundary, reset event type
          if (line === '') {
            currentEvent = 'message';
          }
        }
      }

      port.postMessage({ type: 'STREAM_END' });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      port.postMessage({ type: 'STREAM_ERROR', error: msg });
    }
  });
});

// ── Badge poll lifecycle ─────────────────────────────────────────────────────
// The pending-actions badge poll (1 GET/min/install) used to run forever from
// onInstalled, even with Gmail closed — at N installs that is N req/min of pure
// idle load on the API. Now the alarm exists only while a Gmail tab is open:
// created when one appears, cleared when the last one closes.
const GMAIL_TAB_QUERY = { url: 'https://mail.google.com/*' } as const;

async function hasGmailTab(): Promise<boolean> {
  try {
    const tabs = await chrome.tabs.query(GMAIL_TAB_QUERY);
    return tabs.length > 0;
  } catch {
    return false;
  }
}

async function syncPendingActionsPoll(): Promise<void> {
  const open = await hasGmailTab();
  const existing = await chrome.alarms.get(PENDING_ACTIONS_ALARM);
  if (open && !existing) {
    chrome.alarms.create(PENDING_ACTIONS_ALARM, { periodInMinutes: 1 });
    pollPendingActions();
  } else if (!open && existing) {
    chrome.alarms.clear(PENDING_ACTIONS_ALARM);
    // No poll means no fresh count: clear the badge rather than show a stale number.
    chrome.action.setBadgeText({ text: '' });
  }
}

chrome.tabs.onUpdated.addListener((_tabId, changeInfo) => {
  // A tab navigating to/from Gmail changes its url; `loading` fires first.
  if (changeInfo.url || changeInfo.status === 'loading') syncPendingActionsPoll();
});
chrome.tabs.onRemoved.addListener(() => {
  syncPendingActionsPoll();
});
chrome.runtime.onStartup.addListener(() => {
  syncPendingActionsPoll();
  pruneExpiredChatSessions().catch(() => {});
});

chrome.runtime.onInstalled.addListener((details) => {
  if (details.reason === 'install') {
    chrome.action.openPopup().catch(() => {});
  }
  // Reconcile the badge poll with the current tab set (install/update may
  // happen with Gmail already open).
  syncPendingActionsPoll();
  pruneExpiredChatSessions().catch(() => {});
});

export {};
