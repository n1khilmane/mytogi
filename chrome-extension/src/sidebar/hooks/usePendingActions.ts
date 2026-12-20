/**
 * Data layer for the user-wide pending-actions feed (rollout 05 P2).
 *
 * The service worker is the single owner of GET /pending-actions; this hook
 * asks it to refresh (single-flight, shared with the badge poll), listens for
 * its broadcasts so every Gmail tab shows the same feed, and applies mutation
 * results locally instead of refetching.
 */
import { useCallback, useEffect, useState } from 'react';
import type { PendingThread } from '../../lib/api';
import { fetchPendingActions } from '../../lib/api';

export function usePendingActions() {
  const [pendingActions, setPendingActions] = useState<PendingThread[]>([]);

  const loadPendingActions = useCallback(async (): Promise<boolean> => {
    try {
      const resp = (await chrome.runtime.sendMessage({ type: 'REFRESH_PENDING_ACTIONS' })) as
        | { threads?: PendingThread[] }
        | undefined;
      if (resp && Array.isArray(resp.threads)) {
        setPendingActions(resp.threads);
        return true;
      }
      return false;
    } catch {
      // Service worker unreachable (being restarted) — direct fetch fallback.
      try {
        const data = await fetchPendingActions();
        setPendingActions(data.threads);
        return true;
      } catch {
        return false; // Non-fatal — feed stays stale.
      }
    }
  }, []);

  // Receive pending-actions broadcasts from the service worker (badge poll or
  // another tab's refresh) so every surface shows the same feed.
  useEffect(() => {
    const onMessage = (msg: { type?: string; threads?: PendingThread[] }) => {
      if (msg?.type === 'PENDING_ACTIONS' && Array.isArray(msg.threads)) {
        setPendingActions(msg.threads);
      }
    };
    chrome.runtime.onMessage.addListener(onMessage);
    return () => chrome.runtime.onMessage.removeListener(onMessage);
  }, []);

  // Apply a mutation's result to the feed locally (accept/dismiss/complete of
  // a WOO, prompt handled) instead of refetching the whole user-wide feed —
  // the next badge poll reconciles with server truth anyway.
  const removeFromFeed = useCallback((commitmentId: string) => {
    setPendingActions((prev) =>
      prev.map((t) => ({
        ...t,
        completionPrompts: t.completionPrompts.filter((p) => p.commitmentId !== commitmentId),
        openWOOs: t.openWOOs.filter((c) => c.id !== commitmentId),
        autoCompleted: t.autoCompleted.filter((c) => c.id !== commitmentId),
        reminders: (t.reminders ?? []).filter((c) => c.id !== commitmentId),
      }))
    );
  }, []);

  return { pendingActions, setPendingActions, loadPendingActions, removeFromFeed };
}
