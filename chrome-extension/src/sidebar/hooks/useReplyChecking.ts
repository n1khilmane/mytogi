/**
 * Reply-tracking state (rollout 06 P3 — extracted from Sidebar.tsx, behaviour
 * unchanged). The service worker writes `togi_reply_tracking` after a send; this hook
 * mirrors it into React state, refetches the thread / feed when a reply finishes
 * scanning, and owns the tray confirm / dismiss mutations on those entries.
 */
import { useCallback, useEffect, useState } from 'react';
import type { MutableRefObject } from 'react';
import type { CompletionPrompt, ReplyTrackingEntry } from '../../lib/api';
import { getReplyTracking, setReplyTracking } from '../../lib/storage';
import { normalizeThreadId } from '../../lib/threadId';

export function useReplyChecking(args: {
  messageId: string | null;
  threadIdRef: MutableRefObject<string | null>;
  load: (msgId: string | null) => Promise<void>;
  loadPendingActions: () => Promise<boolean>;
  handlePromptConfirm: (prompt: CompletionPrompt) => Promise<void>;
}) {
  const { messageId, threadIdRef, load, loadPendingActions, handlePromptConfirm } = args;
  // Reply tracking tray — survives navigation (not tied to messageId changes).
  const [replyTracking, setReplyTrackingState] = useState<ReplyTrackingEntry[]>([]);

  // Load reply tracking on mount (once; not tied to messageId).
  useEffect(() => {
    getReplyTracking().then((entries) => setReplyTrackingState(entries));
  }, []);

  useEffect(() => {
    const handler = (changes: { [key: string]: chrome.storage.StorageChange }) => {
      if (!('togi_reply_tracking' in changes)) return;
      const newVal = changes['togi_reply_tracking'].newValue as ReplyTrackingEntry[] | undefined;
      const oldVal = changes['togi_reply_tracking'].oldValue as ReplyTrackingEntry[] | undefined;
      setReplyTrackingState(newVal ?? []);
      // A reply that just finished scanning (processing → terminal) → refresh the
      // authoritative feed so its results appear promptly (the feed no longer reads
      // them from the reply snapshot, so it needs pending-actions to be re-fetched).
      const wasProcessing = (id: string) =>
        (oldVal ?? []).some((e) => normalizeThreadId(e.threadId) === id && e.status === 'processing');
      const newlyDone = (newVal ?? []).some(
        (e) => e.status !== 'processing' && wasProcessing(normalizeThreadId(e.threadId))
      );
      if (newlyDone) loadPendingActions();
      // When the OPEN thread's reply finishes processing server-side (auto-complete,
      // confirm prompt, or counterparty detected → status 'ready'), re-fetch so
      // § Your Commitments and § Waiting On Others reflect the completion immediately,
      // without waiting for a navigation. (Manual mark-done / confirm handle this
      // themselves; this covers the "actually reply to him" path.)
      const tid = threadIdRef.current ? normalizeThreadId(threadIdRef.current) : null;
      if (tid && messageId) {
        const match = (list?: ReplyTrackingEntry[]) =>
          (list ?? []).find((e) => normalizeThreadId(e.threadId) === tid);
        const newEntry = match(newVal);
        const oldEntry = match(oldVal);
        if (newEntry?.status === 'ready' && oldEntry?.status !== 'ready') {
          load(messageId);
        }
      }
    };
    chrome.storage.onChanged.addListener(handler);
    return () => chrome.storage.onChanged.removeListener(handler);
    // threadIdRef is a ref — stable identity, deliberately not a dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [messageId, load, loadPendingActions]);

  // Non-dismissed tray entries (kept for backward compat; no longer rendered as PostReplyTray).
  const activeTrayEntries = replyTracking.filter((e) => e.status !== 'dismissed');

  // Tray confirm: reuse handlePromptConfirm logic then remove from entry.
  const handleTrayConfirm = useCallback(
    async (prompt: CompletionPrompt, entry: ReplyTrackingEntry) => {
      await handlePromptConfirm(prompt);
      setReplyTrackingState((prev) => {
        const updated = prev.map((e) => {
          if (e.threadId !== entry.threadId) return e;
          const remaining = e.confirmPrompts.filter((p) => p.eventId !== prompt.eventId);
          const isEmpty = remaining.length === 0 && e.autoCompleted.length === 0 && e.counterparty.length === 0;
          return { ...e, confirmPrompts: remaining, status: isEmpty ? 'dismissed' as const : e.status };
        });
        setReplyTracking(updated);
        return updated;
      });
    },
    [handlePromptConfirm]
  );

  // Tray / feed dismiss: mark the thread's entry dismissed + persist.
  const dismissReplyEntry = useCallback((threadId: string) => {
    setReplyTrackingState((prev) => {
      const updated = prev.map((e) =>
        e.threadId === threadId ? { ...e, status: 'dismissed' as const } : e
      );
      setReplyTracking(updated);
      return updated;
    });
  }, []);

  return { replyTracking, activeTrayEntries, handleTrayConfirm, dismissReplyEntry };
}
