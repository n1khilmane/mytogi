/**
 * Data layer for the current thread's sidebar payload (rollout 05 P2).
 *
 * Owns the load state machine, the per-thread cache (serve-cached-then-
 * revalidate), the out-of-order-response guard, and the stale-on-error
 * fallback — extracted from Sidebar.tsx so components consume a hook, not
 * api.ts directly. P3 flips the fetch path here to GET /thread-context
 * behind a flag; callers don't change.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { MutableRefObject } from 'react';
import type {
  BackendCommitment,
  CompletionPrompt,
  PendingClosuresResponse,
  PendingFollowupDraftsResponse,
} from '../../lib/api';
import {
  ApiError,
  fetchCommitments,
  fetchCompletionPrompts,
  fetchPendingClosures,
  fetchPendingFollowupDrafts,
  fetchThreadContext,
} from '../../lib/api';
import { markCommittedThread, storage } from '../../lib/storage';
import { threadCache } from '../../lib/cache';
import type { ThreadPayload } from '../../lib/cache';

// 503 auto-retry: 15 s, 30 s, 60 s, 120 s, 240 s, then wait for a thread switch / token change.
const TRANSIENT_RETRY_MS = 15_000;
const TRANSIENT_RETRY_MAX = 5;

// Sticky per-session fallback: a 404 from /thread-context means the backend
// doesn't serve it yet — stop trying until the next service-worker restart.
let threadContextUnavailable = false;

export type DetectionStatus = 'running' | 'idle';

async function fetchThreadPayload(
  msgId: string,
  threadId: string | null,
): Promise<ThreadPayload & { detection: DetectionStatus | null }> {
  if (!threadContextUnavailable && (await storage.getThreadContextEnabled())) {
    try {
      const ctx = await fetchThreadContext(msgId, threadId);
      // The combined response carries the user-wide feed too — push it to the
      // service worker so the badge updates and every Gmail tab's feed syncs
      // without pending-actions being fetched again.
      const feedThreads = ctx.pendingActions?.threads;
      if (feedThreads) {
        chrome.runtime
          .sendMessage({ type: 'PENDING_ACTIONS_PUSH', threads: feedThreads })
          .catch(() => { /* SW restarting — next poll reconciles */ });
      }
      return {
        suggestions: ctx.commitments,
        prompts: ctx.completionPrompts,
        closures: ctx.pendingClosures,
        followups: ctx.pendingFollowupDrafts,
        // Rollout 06: present only when the server flag is on; never cached.
        detection: ctx.detection?.status === 'running' ? 'running' : ctx.detection ? 'idle' : null,
      };
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.status === 503)) {
        // 401: token problem, load() owns it. 503 (incl. a failed renewal): the 4 legacy GETs
        // would each hit the same wall and add refresh traffic; load() retries with backoff.
        throw err;
      }
      if (err instanceof ApiError && err.status === 404) {
        threadContextUnavailable = true; // endpoint not deployed — stop trying this session
      } else {
        // Any other failure (5xx, timeout, malformed body): use the legacy
        // path for this load only — a bug in the new endpoint must degrade,
        // not break thread-open for flagged-in users.
        console.warn('[togi] thread-context failed, using legacy path', err);
      }
    }
  }
  // Legacy 4-call path (also the fallback until /thread-context is deployed).
  const [suggestions, prompts, closures, followups] = await Promise.all([
    fetchCommitments(msgId, threadId, true),
    fetchCompletionPrompts(msgId, threadId),
    fetchPendingClosures(threadId),
    fetchPendingFollowupDrafts(threadId),
  ]);
  return { suggestions, prompts, closures, followups, detection: null };
}

export type ThreadState =
  | { status: 'no-token' }
  | { status: 'no-email' }
  | { status: 'loading' }
  | { status: 'loaded'; loadSeq: number; suggestions: BackendCommitment[]; prompts: CompletionPrompt[]; closures: PendingClosuresResponse; followups: PendingFollowupDraftsResponse; detection?: DetectionStatus | null }
  | { status: 'error'; message: string };

export type LoadedThreadState = Extract<ThreadState, { status: 'loaded' }>;

export function useThreadData(threadIdRef: MutableRefObject<string | null>) {
  const [state, setState] = useState<ThreadState>({ status: 'loading' });
  const [hasToken, setHasToken] = useState(false);
  // Serving a cached payload after a failed revalidate — renders a quiet
  // "showing recent data" note instead of a silent empty sidebar.
  const [servingStale, setServingStale] = useState(false);
  // Monotonic sequence guarding against out-of-order load() completions: the
  // fetches ride the service-worker proxy and can't be aborted, so a fetch for
  // a thread the user already left is DISCARDED here instead — no cross-thread
  // state bleed. (Effective equivalent of AbortController for the proxy path.)
  const loadSeqRef = useRef(0);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => clearTimeout(retryTimerRef.current), []);

  // `attempt` is internal (503 auto-retry); callers always pass just the message id.
  const load = useCallback(async function run(msgId: string | null, attempt = 0) {
    clearTimeout(retryTimerRef.current);
    const seq = ++loadSeqRef.current;
    const token = await storage.getToken();

    if (!token) {
      setHasToken(false);
      setState({ status: 'no-token' });
      return;
    }

    setHasToken(true);

    if (!msgId) {
      setState({ status: 'no-email' });
      return;
    }

    // Serve-cached-then-revalidate: a reopen within the TTL renders instantly
    // from the per-thread cache; the network fetch below still refreshes it.
    const cached = threadCache.get(msgId);
    if (cached) {
      setState({ status: 'loaded', loadSeq: seq, ...cached });
    } else if (attempt === 0) {
      setState({ status: 'loading' }); // an auto-retry keeps the error on screen: no flicker
    }

    try {
      // One combined GET when the P3 flag is on (with automatic fallback),
      // else the 4 parallel GETs — same payload shape either way.
      const fetchAll = () => fetchThreadPayload(msgId, threadIdRef.current);
      // A mutation mid-flight bumps the cache generation; this payload then
      // predates it and must not reach the cache or overwrite the locally
      // applied mutation — refetch once for post-mutation data.
      let cacheGen = threadCache.generation();
      let result = await fetchAll();
      if (seq !== loadSeqRef.current) return; // user navigated away — discard
      if (cacheGen !== threadCache.generation()) {
        cacheGen = threadCache.generation();
        result = await fetchAll();
        if (seq !== loadSeqRef.current) return;
        if (cacheGen !== threadCache.generation()) return; // still churning — next open refetches
      }
      const { suggestions, prompts, closures, followups, detection } = result;
      threadCache.set(msgId, { suggestions, prompts, closures, followups });
      setServingStale(false);
      setState({ status: 'loaded', loadSeq: seq, suggestions, prompts, closures, followups, detection });
      // Mark this thread as "has commitments" so the compose-sent hook can
      // decide whether to fire REPLY_SENT.
      const hasUserCommitments = suggestions.some(
        (s) =>
          s.outputClass === 'user_commitment' &&
          (s.status === 'detected' || s.status === 'pending')
      );
      if (hasUserCommitments && threadIdRef.current) {
        markCommittedThread(threadIdRef.current);
      }
    } catch (err) {
      if (seq !== loadSeqRef.current) return; // stale failure — ignore
      if (err instanceof ApiError && err.status === 401) {
        // Show signed-out, but keep the stored session: extensionFetch already tried to renew,
        // and only a refused refresh (lib/session.ts) really ends it.
        setHasToken(false);
        setState({ status: 'no-token' });
      } else {
        if (cached) {
          // Transient failure (the transport already retried once, honoring
          // Retry-After): keep showing the cached payload rather than an error.
          setServingStale(true);
        } else {
          const msg = err instanceof Error ? err.message : 'Failed to load suggestions';
          setState({ status: 'error', message: msg });
        }
        // Any 503 (backend overloaded, or a failed session renewal mapped by
        // lib/session.ts renewalFailedStatus): retry with backoff instead of waiting
        // for a thread switch or a Gmail reload.
        if (err instanceof ApiError && err.status === 503 && attempt < TRANSIENT_RETRY_MAX) {
          retryTimerRef.current = setTimeout(() => {
            if (seq === loadSeqRef.current) run(msgId, attempt + 1);
          }, TRANSIENT_RETRY_MS * 2 ** attempt);
        }
      }
    }
    // threadIdRef is a ref — stable identity, deliberately not a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return { state, setState, hasToken, setHasToken, servingStale, load };
}
