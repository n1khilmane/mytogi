/**
 * Re-detect flow for the open email (rollout 06 P3 — extracted from Sidebar.tsx,
 * behaviour unchanged): Wand click → thread picker → sequential POST re-detect →
 * poll redetect-status until done; resumes polling when the user navigates back to a
 * message whose re-detect is still running.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import { ApiError, getRedetectStatus, redetectMessage } from '../../lib/api';
import type { ThreadState } from './useThreadData';

export type RedetectStatus = 'idle' | 'loading' | 'success';

export function useRedetect(args: {
  messageId: string | null;
  threadIdRef: MutableRefObject<string | null>;
  load: (msgId: string | null) => Promise<void>;
  setState: Dispatch<SetStateAction<ThreadState>>;
  setHasToken: (v: boolean) => void;
}) {
  const { messageId, threadIdRef, load, setState, setHasToken } = args;
  // Re-detect button UX state: 'idle' | 'loading' | 'success'
  const [redetectStatus, setRedetectStatus] = useState<RedetectStatus>('idle');
  // Re-detect thread picker: Wand click opens this rather than auto-firing.
  const [showRedetectPicker, setShowRedetectPicker] = useState(false);

  // Poll the current email's re-detect status while a pipeline is running.
  // Owned inside handleRedetect / messageId-change effect below.
  const pollIntervalRef = useRef<number | null>(null);

  const stopPolling = useCallback(() => {
    if (pollIntervalRef.current !== null) {
      clearInterval(pollIntervalRef.current);
      pollIntervalRef.current = null;
    }
  }, []);

  const startPolling = useCallback((msgId: string) => {
    stopPolling();
    const tick = async () => {
      try {
        const s = await getRedetectStatus(msgId);
        if (s.status === 'done') {
          stopPolling();
          setRedetectStatus('success');
          // Refresh suggestions now that the backend has written them.
          load(msgId);
          setTimeout(() => setRedetectStatus('idle'), 1500);
        } else if (s.status === 'failed') {
          stopPolling();
          setRedetectStatus('idle');
          setState({ status: 'error', message: s.error || 'Re-detection failed' });
        } else if (s.status === 'idle') {
          // Task finished + TTL expired, or never started. Refresh and clear loading.
          stopPolling();
          setRedetectStatus('idle');
          load(msgId);
        }
        // status === 'pending' → keep polling
      } catch (err) {
        // Transient failure — keep polling.
        console.warn('[togi] redetect poll failed', err);
      }
    };
    // First tick after 2s, then every 3s.
    pollIntervalRef.current = window.setInterval(tick, 3000);
    window.setTimeout(tick, 500);
  }, [load, stopPolling, setState]);

  // Wand click: open the thread picker so the user chooses which messages to
  // re-detect. Falls back to single-message redetect when threadId is missing
  // (rare; would only happen if Gmail DOM hasn't exposed the thread perm-id).
  const handleRedetect = useCallback(async () => {
    if (!messageId || redetectStatus === 'loading') return;
    if (threadIdRef.current) {
      setShowRedetectPicker(true);
      return;
    }
    // Fallback path — single-message redetect when no threadId is available.
    setRedetectStatus('loading');
    try {
      await redetectMessage(messageId);
      startPolling(messageId);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        // Show signed-out, but keep the stored session: extensionFetch already tried to renew,
        // and only a refused refresh (lib/session.ts) really ends it.
        setHasToken(false);
        setState({ status: 'no-token' });
      } else {
        const msg = err instanceof Error ? err.message : 'Re-detect failed';
        setState({ status: 'error', message: msg });
      }
      setRedetectStatus('idle');
    }
  }, [messageId, threadIdRef, redetectStatus, startPolling, setHasToken, setState]);

  // Multi-message re-detect: enqueue the per-message redetect SEQUENTIALLY.
  // (Was Promise.all — firing N POSTs at once, plus the on-open data fetches,
  // burst past the server's request rate limit and 503'd unrelated calls,
  // which read as a dropped session. One-at-a-time stays under the limit.)
  // We poll on the *current* messageId only — background tasks for the others
  // run server-side; their commitments are picked up by the load() refresh.
  const handleMultiRedetect = useCallback(async (ids: string[]) => {
    if (ids.length === 0) return;
    setShowRedetectPicker(false);
    setRedetectStatus('loading');
    try {
      for (const id of ids) {
        await redetectMessage(id);
      }
      const pollId = messageId && ids.includes(messageId) ? messageId : ids[ids.length - 1];
      startPolling(pollId);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        // Show signed-out, but keep the stored session: extensionFetch already tried to renew,
        // and only a refused refresh (lib/session.ts) really ends it.
        setHasToken(false);
        setState({ status: 'no-token' });
      } else {
        const msg = err instanceof Error ? err.message : 'Re-detect failed';
        setState({ status: 'error', message: msg });
      }
      setRedetectStatus('idle');
    }
  }, [messageId, startPolling, setHasToken, setState]);

  // When the active email changes, check whether a re-detect is already
  // running for it (e.g. the user kicked it off, navigated away, and came
  // back). If so, show the loading state and resume polling.
  useEffect(() => {
    stopPolling();
    setRedetectStatus('idle');
    if (!messageId) return;
    let cancelled = false;
    (async () => {
      try {
        const s = await getRedetectStatus(messageId);
        if (cancelled) return;
        if (s.status === 'pending') {
          setRedetectStatus('loading');
          startPolling(messageId);
        }
      } catch {
        // Non-fatal — if status check fails just stay idle.
      }
    })();
    return () => {
      cancelled = true;
      stopPolling();
    };
  }, [messageId, startPolling, stopPolling]);

  return { redetectStatus, showRedetectPicker, setShowRedetectPicker, handleRedetect, handleMultiRedetect };
}
