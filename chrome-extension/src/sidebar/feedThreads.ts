import type { PendingThread, ReplyTrackingEntry } from '../lib/api';
import { normalizeThreadId } from '../lib/threadId';
import type { FeedThread } from './NeedsAttentionFeed';

/**
 * Build the merged NeedsAttentionFeed data:
 *   pendingActions threads (from server) UNION SW processing entries (reply just sent),
 *   excluding the currently-open thread and locally-dismissed threads.
 *   Keyed by normalizeThreadId to prevent hex vs decimal duplicate cards.
 */
export function buildFeedThreads(args: {
  pendingActions: PendingThread[];
  replyTracking: ReplyTrackingEntry[];
  currentThreadId: string | null;
  dismissedThreads: Set<string>;
  ackCompleted: Set<string>;
  ackReminders: Set<string>;
}): FeedThread[] {
  const { pendingActions, replyTracking, currentThreadId, dismissedThreads, ackCompleted, ackReminders } = args;
  const map = new Map<string, FeedThread>();
  const normCurrent = currentThreadId ? normalizeThreadId(currentThreadId) : null;

  // 1. Server pending-actions
  for (const pt of pendingActions) {
    const normId = normalizeThreadId(pt.threadId);
    if (normId === normCurrent) continue;
    if (dismissedThreads.has(normId) || dismissedThreads.has(pt.threadId)) continue;
    const autoCompleted = pt.autoCompleted.filter((c) => !ackCompleted.has(c.id));
    const reminders = (pt.reminders ?? []).filter((c) => !ackReminders.has(c.id));
    // Skip a thread whose only content is an already-acknowledged completion/reminder.
    if (!pt.completionPrompts.length && !pt.openWOOs.length && !autoCompleted.length && !reminders.length) continue;
    map.set(normId, {
      threadId: pt.threadId,
      subject: pt.subject,
      completionPrompts: pt.completionPrompts,
      openWOOs: pt.openWOOs,
      autoCompleted,
      reminders,
      processing: false,
    });
  }

  // 2. Reply-tracking entries contribute ONLY the live "Checking your reply…"
  //    placeholder (status 'processing'). Once the scan finishes, the entry goes
  //    terminal and pending-actions is the SINGLE source of truth for the thread's
  //    content. Reusing the reply snapshot (counterparty/autoCompleted/prompts) here
  //    resurrected WOOs and completions the user had already accepted/acknowledged —
  //    the snapshot is frozen at reply time and never reflects later actions.
  for (const entry of replyTracking) {
    if (entry.status !== 'processing') continue;
    const normId = normalizeThreadId(entry.threadId);
    if (normId === normCurrent) continue;
    if (dismissedThreads.has(normId) || dismissedThreads.has(entry.threadId)) continue;
    const existing = map.get(normId);
    if (existing) {
      map.set(normId, { ...existing, processing: true, lastActionAt: entry.since });
    } else {
      map.set(normId, {
        threadId: entry.threadId,
        subject: null,
        completionPrompts: [],
        openWOOs: [],
        autoCompleted: [],
        reminders: [],
        processing: true,
        lastActionAt: entry.since,
      });
    }
  }

  return Array.from(map.values());
}
