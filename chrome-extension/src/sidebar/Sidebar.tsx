import { useState, useEffect, useCallback, useRef } from 'react';
import { Wand2, Plus } from 'lucide-react';
import type { BackendCommitment, CompletionPrompt, DismissPayload, PeopleBody, ProjectRef } from '../lib/api';
import {
  fetchCommitments, acceptCommitment, reportFalseNegative,
  createTask, createCommitmentFromEmail, fetchThreadMessages, ApiError,
  completeCommitment, reopenCommitment,
  viewCompletionPrompt, dismissCompletionPrompt,
  fetchPendingClosures, confirmClosure, dismissClosureSuggestion, reopenClosure, editCommitment,
  ackFulfilledClosure,
  composeFollowupDraft, markFollowupSent,
  rejectFollowupDraft, editFollowupDraft, generateFollowupForContext,
  overrideWaitingOnDate,
  createWaitingOnStandalone, fetchUserSettings, fetchIdentity, fetchContexts, setPeople,
  fetchAgenda, setAgendaPosition,
} from '../lib/api';
import { useDetectionStatus } from './hooks/useDetectionStatus';
import { storage } from '../lib/storage';
import type { Me } from './cards/model';
import { C, initials } from './ui/tokens';
import { useThreadData } from './hooks/useThreadData';
import { usePendingActions } from './hooks/usePendingActions';
import { useRedetect } from './hooks/useRedetect';
import { useReplyChecking } from './hooks/useReplyChecking';
import { normalizeThreadId } from '../lib/threadId';
import { ownershipOf } from '../lib/ownership';
import { buildFeedThreads } from './feedThreads';
import { SidebarHeader, type SidebarTab } from './SidebarHeader';
import { SidebarDialogs, type DismissingWoo, type MissedCompletionTarget, type PlacingState } from './SidebarDialogs';
import { YourCommitmentsSection } from './sections/YourCommitmentsSection';
import { WaitingOnSection } from './sections/WaitingOnSection';
import { ConnectPrompt } from './ConnectPrompt';
import { LoadingSkeleton } from './LoadingSkeleton';
import { ChatPanel } from './ChatPanel';
import { NeedsAttentionFeed, type FeedThread } from './NeedsAttentionFeed';
import type { AddCommitmentFields } from './AddTaskDialog';
import type { WaitingOnAddFields } from './WaitingOnAddDialog';
import type { ContentPanelView } from '@inboxsdk/core';

interface Props {
  messageId: string | null;
  threadId: string | null;
  /** InboxSDK panel handle — used to auto-open/close the docked sidebar. */
  panelView?: ContentPanelView | null;
}

// Chat is hidden for now (per product). Flip to true to restore the Chat tab +
// panel — the ChatPanel code is kept intact.
const ENABLE_CHAT = false;

export function Sidebar({ messageId, threadId, panelView }: Props) {
  // Keep current threadId reachable from non-reactive callbacks (load/redetect
  // poll handlers) without forcing them into useCallback dep arrays.
  const threadIdRef = useRef(threadId);
  useEffect(() => {
    threadIdRef.current = threadId;
  }, [threadId]);
  // The deleted draft-edit flow (EditPanel) left one `togi_drafts_<messageId>` key per
  // opened message in chrome.storage.local; sweep them once per sidebar mount.
  useEffect(() => {
    chrome.storage.local.get(null).then((all) => {
      const stale = Object.keys(all).filter((k) => k.startsWith('togi_drafts_'));
      if (stale.length) return chrome.storage.local.remove(stale);
    }).catch(() => { /* best-effort */ });
  }, []);
  // Data layer (rollout 05 P2): thread payload + user-wide feed live in hooks;
  // this component renders and orchestrates.
  const { state, setState, hasToken, setHasToken, servingStale, load } = useThreadData(threadIdRef);
  // Locally-dismissed counterparty waiting cards (session-only). Keyed on the loaded
  // payload's sequence, so every load (navigation, refresh, re-detect) starts empty and a
  // card hidden on thread A reappears on the next visit if the best-effort server
  // dismiss did not stick. Local mutations keep the same payload, so they keep the set.
  const loadSeq = state.status === 'loaded' ? state.loadSeq : -1;
  const [dismissedWaitingState, setDismissedWaitingState] = useState<{ seq: number; ids: Set<string> }>({ seq: -1, ids: new Set() });
  const dismissedWaiting = dismissedWaitingState.seq === loadSeq ? dismissedWaitingState.ids : new Set<string>();
  const setDismissedWaiting = useCallback((update: (prev: Set<string>) => Set<string>) => {
    setDismissedWaitingState((prev) => ({ seq: loadSeq, ids: update(prev.seq === loadSeq ? prev.ids : new Set()) }));
  }, [loadSeq]);
  const { pendingActions, setPendingActions, loadPendingActions, removeFromFeed } = usePendingActions();
  const [activeTab, setActiveTab] = useState<SidebarTab>('suggestions');
  // Manual "+ Add task" flow: dialog open state + transient success toast.
  const [addingTask, setAddingTask] = useState(false);
  // Counterparty pre-fill for the "add commitment" dialog (resolved from the open email).
  const [manualCp, setManualCp] = useState<{ name: string; email: string } | null>(null);
  const [addedToast, setAddedToast] = useState(false);
  // "Add & place…" reorder wheel: the just-added task awaiting an agenda position.
  const [placing, setPlacing] = useState<PlacingState | null>(null);
  // "Show completed" lives here, not in the section, so it survives reloads / re-detects
  // (the section unmounts while the thread payload is loading).
  const [showCompleted, setShowCompleted] = useState(false);
  // Locally-acknowledged "fulfilled" closure cards — hide them across reloads (the
  // closure is legit; the user just doesn't want the notice anymore). Persisted.
  const [dismissedClosures, setDismissedClosures] = useState<Set<string>>(new Set());
  // Current loaded suggestions, reachable from non-reactive callbacks.
  const suggestionsRef = useRef<BackendCommitment[]>([]);
  // WOO manual-add dialog
  const [showWOODialog, setShowWOODialog] = useState(false);
  // Per-user default-due for waiting-ons (null=unset→7, 0=off, N=N days). Fetched once.
  const [woDefaultDueDays, setWoDefaultDueDays] = useState<number | null>(null);
  // WOO / closure feedback dialogs (dismiss-with-reason + "missed a WOO" false-negative).
  const [dismissingWoo, setDismissingWoo] = useState<DismissingWoo | null>(null);
  const [dismissingClosureSug, setDismissingClosureSug] = useState<{ id: string; title: string } | null>(null);
  const [showWOOFalseNegDialog, setShowWOOFalseNegDialog] = useState(false);
  // Dismissed feed threads — PERSISTED across reloads (mirrors togi_ack_completed) so a
  // thread the user X-ed out of NEEDS YOUR ATTENTION doesn't reappear on Gmail refresh.
  const [dismissedFeedThreads, setDismissedFeedThreads] = useState<Set<string>>(new Set());
  // Acknowledged auto-completed commitment ids — PERSISTED so a "✓ Completed" card
  // the user has already seen doesn't reappear (and re-fade) on every Gmail reload
  // while it's still inside the backend's 24h undo window. Keyed by commitment id,
  // not thread, so a genuinely NEW action on the same thread still surfaces.
  const [ackCompleted, setAckCompleted] = useState<Set<string>>(new Set());
  const [ackReminders, setAckReminders] = useState<Set<string>>(new Set());
  // "Togi should've detected this completed" — the open commitment whose completing
  // email the user is picking (null = picker closed).
  // threadId: the commitment's own thread when it isn't the open one (WOO cards in the
  // feed / § WOO section can come from other threads).
  const [missedCompletionFor, setMissedCompletionFor] = useState<MissedCompletionTarget | null>(null);
  // Rollout 06: v14 cards behind a client flag (default off) + the current user's
  // identity for the who-strip avatar.
  const [uiV14, setUiV14] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [projects, setProjects] = useState<ProjectRef[]>([]);
  // v14 "Edit" on a suggested card → AddTaskDialog in edit mode.
  const [editingCommitment, setEditingCommitment] = useState<BackendCommitment | null>(null);
  useEffect(() => {
    storage.getUiV14Enabled().then(setUiV14).catch(() => { /* default off */ });
  }, []);
  useEffect(() => {
    if (!uiV14 || !hasToken) return;
    fetchIdentity()
      .then((id) => setMe({ name: id.displayName || id.primaryEmail, email: id.primaryEmail, initials: initials(id.displayName, id.primaryEmail) }))
      .catch(() => { /* avatar falls back to "ME" */ });
    fetchContexts().then(setProjects).catch(() => { /* Project ▾ stays read-only */ });
  }, [uiV14, hasToken]);
  // Who-strip / Hand off / Back to me (PATCH /people): apply the returned row in
  // place; a hidden card (neither holder nor owner is you) leaves the list.
  const handlePeopleChange = useCallback(async (id: string, body: PeopleBody): Promise<BackendCommitment | null> => {
    const r = await setPeople(id, body);
    setState((prev) => prev.status === 'loaded'
      ? { ...prev, suggestions: r.hidden ? prev.suggestions.filter((s) => s.id !== id) : prev.suggestions.map((s) => (s.id === id ? r.commitment : s)) }
      : prev);
    loadPendingActions();
    return r.hidden ? null : r.commitment;
  }, [setState, loadPendingActions]);
  // "Checking…" → poll while the scan runs; on idle refetch and remember what was
  // there before so the sections can say "Nothing new" when no card appeared.
  const [nothingBaseline, setNothingBaseline] = useState<{ messageId: string; ids: string[] } | null>(null);
  const detection = useDetectionStatus({
    enabled: uiV14,
    messageId,
    threadId,
    initial: state.status === 'loaded' ? state.detection ?? null : null,
    onIdle: (msgId) => {
      setNothingBaseline({ messageId: msgId, ids: suggestionsRef.current.map((s) => s.id) });
      load(msgId);
    },
  });
  const nothingNew =
    !!nothingBaseline && nothingBaseline.messageId === messageId && detection === 'idle' &&
    state.status === 'loaded' && state.suggestions.every((s) => nothingBaseline.ids.includes(s.id));
  const handleEditSubmit = useCallback(async (fields: AddCommitmentFields) => {
    if (!editingCommitment) return;
    await editCommitment(editingCommitment.id, {
      title: fields.title,
      description: fields.description ?? undefined,
      notes: fields.notes ?? undefined,
      link: fields.link ?? undefined,
      dueDate: fields.dueDate ?? null,
      reminderDate: fields.reminderDate ?? null,
      estimatedMinutes: fields.estimatedMinutes ?? null,
    });
    setEditingCommitment(null);
    if (messageId) load(messageId);
  }, [editingCommitment, messageId, load]);
  const openInApp = useCallback((taskId: string | null) => {
    chrome.runtime.sendMessage({ type: 'OPEN_TOGI', task: taskId ?? undefined });
  }, []);

  // The needs-attention feed is per-user, not per-thread: fetch it once on
  // mount and after mutations (handlers below call loadPendingActions), not on
  // every thread open. It was the 5th GET per open; the service worker already
  // polls the same endpoint for the badge.
  // The guard flips only on a successful fetch, so a failed first load (offline,
  // cold token) retries on the next thread open instead of sticking for the mount.
  const pendingActionsLoadedRef = useRef(false);
  useEffect(() => {
    load(messageId);
    if (!pendingActionsLoadedRef.current) {
      loadPendingActions().then((ok) => {
        if (ok) pendingActionsLoadedRef.current = true;
      });
    }
  }, [messageId, load, loadPendingActions]);

  // Keep a ref of the loaded suggestions for non-reactive callbacks.
  useEffect(() => {
    if (state.status === 'loaded') suggestionsRef.current = state.suggestions;
  }, [state]);

  // === Completion Detection (V1) handlers ===

  // Manual / cascade complete from a SuggestionCard. Returns undoUntil so the
  // card can render the time-bounded Undo affordance without polling.
  const handleComplete = useCallback(
    async (id: string): Promise<string | null> => {
      const result = await completeCommitment(id);
      // Mutate local state so filters/sort reflect the new status without a refetch.
      setState((prev) =>
        prev.status === 'loaded'
          ? {
              ...prev,
              suggestions: prev.suggestions.map((s) =>
                s.id === id
                  ? { ...s, status: 'completed', completedAt: new Date().toISOString() }
                  : s
              ),
            }
          : prev
      );
      // Completing your commitment (manual mark-done OR reply) is what surfaces the
      // thread's waiting-on. Silently re-fetch so § WAITING ON OTHERS shows it (the
      // backend ungates counterparty rows once the thread has a completed commitment),
      // then refresh the needs-attention feed.
      if (messageId) {
        try {
          const fresh = await fetchCommitments(messageId, threadIdRef.current, true);
          setState((prev) => (prev.status === 'loaded' ? { ...prev, suggestions: fresh } : prev));
        } catch { /* keep the optimistic local state */ }
      }
      loadPendingActions();
      return result.undoUntil;
    },
    [messageId, loadPendingActions, setState]
  );

  const handleReopen = useCallback(async (id: string, payload?: DismissPayload): Promise<void> => {
    await reopenCommitment(id, payload);
    setState((prev) =>
      prev.status === 'loaded'
        ? {
            ...prev,
            suggestions: prev.suggestions.map((s) =>
              s.id === id
                ? {
                    ...s,
                    status: s.acceptedAt ? 'pending' : 'detected',
                    completedAt: null,
                  }
                : s
            ),
          }
        : prev
    );
    // Reconcile every surface from server truth so no stale "completed" copy lingers —
    // e.g. the NEEDS YOUR ATTENTION auto-completed entry (pending-actions no longer
    // returns the reopened commitment as completed). Without this, undo leaves the old
    // completed card visible alongside the reverted one.
    if (messageId) load(messageId);
    loadPendingActions();
  }, [messageId, load, loadPendingActions, setState]);

  // Accept a Ch2/Ch3 confirm prompt: close the commitment via /complete with
  // the original channel attribution + classifier confidence. Removes the
  // Counterparty closure (Spec 4) handlers. The card self-hides on success; the
  // backing list refreshes on the next message open.
  const handleClosureConfirm = useCallback(async (recordId: string) => {
    try { await confirmClosure(recordId); } catch (e) { console.error('[togi] closure confirm failed', e); }
  }, []);
  const handleClosureDismiss = useCallback(async (recordId: string, payload?: DismissPayload) => {
    try {
      await dismissClosureSuggestion(recordId, payload);
      const fresh = await fetchPendingClosures(threadIdRef.current);
      setState((prev) => prev.status === 'loaded' ? { ...prev, closures: fresh } : prev);
    } catch (e) { console.error('[togi] closure dismiss failed', e); }
  }, [setState]);
  const handleClosureReopen = useCallback(async (recordId: string) => {
    try { await reopenClosure(recordId, 'reject'); } catch (e) { console.error('[togi] closure reopen failed', e); }
  }, []);
  // Dismiss the "fulfilled" notice — purely local ack (no backend state change; the
  // closure stays closed). Persist so it doesn't reappear on reload.
  const handleClosureAck = useCallback((recordId: string) => {
    setDismissedClosures((prev) => {
      const next = new Set(prev).add(recordId);
      chrome.storage.local.set({ togi_ack_closures: [...next] });
      return next;
    });
    // Record a backend confirm-feedback row (the user accepted the auto-close as correct).
    // Best-effort — the local hide still applies if the call fails.
    ackFulfilledClosure(recordId).catch(() => {});
  }, []);

  // Inline edit on a "fulfilled" closure card → refresh the closure list from the server.
  const handleClosureEdit = useCallback(async (recordId: string, fields: Parameters<typeof editCommitment>[1]) => {
    await editCommitment(recordId, fields);
    const fresh = await fetchPendingClosures(threadIdRef.current);
    setState((prev) => prev.status === 'loaded' ? { ...prev, closures: fresh } : prev);
  }, [setState]);

  // Follow-up draft (Spec 5) handlers. The card self-hides; backing list refreshes on
  // the next message open.
  const handleFollowupCompose = useCallback(async (draftId: string) => {
    try { await composeFollowupDraft(draftId); } catch (e) { console.error('[togi] followup compose failed', e); }
  }, []);
  const handleFollowupMarkSent = useCallback(async (draftId: string) => {
    try { await markFollowupSent(draftId); } catch (e) { console.error('[togi] followup mark-sent failed', e); }
  }, []);
  const handleFollowupReject = useCallback(async (draftId: string, reason: string) => {
    try { await rejectFollowupDraft(draftId, reason); } catch (e) { console.error('[togi] followup reject failed', e); }
  }, []);
  const handleFollowupSave = useCallback(async (draftId: string, subject: string, body: string) => {
    try { await editFollowupDraft(draftId, { subject, body }); } catch (e) { console.error('[togi] followup edit failed', e); }
  }, []);

  // prompt card and marks the matching suggestion completed in local state.
  const handlePromptConfirm = useCallback(async (prompt: CompletionPrompt) => {
    await completeCommitment(prompt.commitmentId, {
      channel: prompt.channel,
      confidence: prompt.confidence,
      artifactId: prompt.artifactId ?? undefined,
      coverage: prompt.coverage ?? undefined,
    });
    setState((prev) =>
      prev.status === 'loaded'
        ? {
            ...prev,
            prompts: prev.prompts.filter((p) => p.eventId !== prompt.eventId),
            suggestions: prev.suggestions.map((s) =>
              s.id === prompt.commitmentId
                // closureChannel set optimistically so an Undo before the refetch below
                // lands still opens the "why undo?" dialog (auto-close = always a ticket).
                ? { ...s, status: 'completed', completedAt: new Date().toISOString(), closureChannel: prompt.channel }
                : s
            ),
          }
        : prev
    );
    // Confirming completion (prompts are always Ch2/Ch3) surfaces the thread's
    // waiting-on — silently re-fetch so § WAITING ON OTHERS shows it (now ungated
    // by the backend), then refresh the feed.
    if (messageId) {
      try {
        const fresh = await fetchCommitments(messageId, threadIdRef.current, true);
        setState((prev) => (prev.status === 'loaded' ? { ...prev, suggestions: fresh } : prev));
      } catch { /* keep local state */ }
    }
    loadPendingActions();
  }, [messageId, loadPendingActions, setState]);

  const handlePromptDismiss = useCallback(async (prompt: CompletionPrompt, payload?: DismissPayload) => {
    await dismissCompletionPrompt(prompt.commitmentId, prompt.artifactId, prompt.channel, payload);
    setState((prev) =>
      prev.status === 'loaded'
        ? { ...prev, prompts: prev.prompts.filter((p) => p.eventId !== prompt.eventId) }
        : prev
    );
    removeFromFeed(prompt.commitmentId);
  }, [removeFromFeed, setState]);

  const handlePromptViewed = useCallback(async (prompt: CompletionPrompt) => {
    // Skip the network call if the server already knows this prompt was viewed.
    if (prompt.firstViewedAt) return;
    await viewCompletionPrompt(prompt.commitmentId);
  }, []);

  // "Togi should've detected this completed": user picked the email that completed
  // an open commitment. Close it referencing that email; reportMissed makes the
  // backend file the missed-completion dev ticket in the same request (the old
  // separate /feedback/false-negative call 404'd whenever the picked email was
  // one Togi never processed — own sent reply, unscanned inbound — and the
  // ticket silently never existed).
  const handleMissedCompletionSelect = useCallback(async (commitmentId: string, gmailMessageId: string) => {
    await completeCommitment(commitmentId, { channel: 'manual', artifactId: gmailMessageId, reportMissed: true });
    setState((prev) =>
      prev.status === 'loaded'
        ? {
            ...prev,
            suggestions: prev.suggestions.map((s) =>
              s.id === commitmentId
                ? { ...s, status: 'completed', completedAt: new Date().toISOString() }
                : s
            ),
          }
        : prev
    );
    setMissedCompletionFor(null);
    loadPendingActions();
  }, [loadPendingActions, setState]);

  // Handle WOO manual-add dialog submission.
  // The backend files the manual_woo_add dev ticket in this same request against
  // fields.messageId (the email the user picked as "should have triggered this").
  // The old separate /feedback/false-negative call 404'd on unprocessed emails and
  // the ticket silently never existed.
  async function handleWOOAdd(fields: WaitingOnAddFields) {
    await createWaitingOnStandalone({
      title: fields.title,
      counterpartyName: fields.counterpartyName || null,
      counterpartyEmail: fields.counterpartyEmail || null,
      threadId: threadIdRef.current,
      messageId: fields.messageId || messageId,
      dueDate: fields.dueDate || null,
    });
    setShowWOODialog(false);
    setManualCp(null);
    setAddedToast(true);
    window.setTimeout(() => setAddedToast(false), 1800);
    if (messageId) load(messageId);
    loadPendingActions();
  }

  // Fetch the per-user default-due setting once (best-effort; drives the WOO add default).
  useEffect(() => {
    fetchUserSettings()
      .then((s) => setWoDefaultDueDays(s.waitingOnDefaultDueDays))
      .catch(() => { /* keep null → treated as unset (7d) */ });
  }, []);

  // yyyy-mm-dd default due for the WOO dialog: null=unset→7d, 0=off→blank, N=N days.
  function computeWooDefaultDue(): string {
    const days = woDefaultDueDays == null ? 7 : woDefaultDueDays;
    if (days <= 0) return '';
    const d = new Date();
    d.setDate(d.getDate() + days);
    return d.toISOString().slice(0, 10);
  }

  // Resolve the open email's sender so the "add commitment" / WOO dialogs pre-fill (editable).
  async function resolveSenderIntoManualCp() {
    setManualCp(null);
    const tid = threadIdRef.current;
    if (!tid) return;
    try {
      const msgs = await fetchThreadMessages(tid);
      const current = msgs.find((m) => m.id === messageId) ?? msgs[msgs.length - 1];
      if (current) setManualCp({ name: current.senderName || '', email: current.senderEmail || '' });
    } catch { /* leave blank — the user can type it */ }
  }

  // Open the "add commitment" dialog with the sender pre-filled.
  async function openAddDialog() {
    setAddingTask(true);
    await resolveSenderIntoManualCp();
  }

  // Open the "track a waiting-on" dialog with sender name/email pre-filled.
  async function openWOODialog() {
    setShowWOODialog(true);
    await resolveSenderIntoManualCp();
  }

  // Manual add. Creates a real, thread-linked commitment (immediately accepted) so it
  // shows in the sidebar and flows through completion/counterparty detection like a
  // detected one — plus a best-effort `manual_add` feedback note so the dashboard can
  // audit the miss. Falls back to a plain task only when there's no email context.
  async function handleManualAdd(fields: AddCommitmentFields, place: boolean) {
    let newTaskId: string | null;
    if (messageId) {
      const res = await createCommitmentFromEmail({
        gmailMessageId: messageId,
        threadId: threadIdRef.current,
        title: fields.title,
        description: fields.description,
        status: fields.status,
        estimatedMinutes: fields.estimatedMinutes,
        counterpartyName: fields.counterpartyName,
        counterpartyEmailOrDomain: fields.counterpartyEmailOrDomain,
        dueDate: fields.dueDate ?? null,
        reminderDate: fields.reminderDate ?? null,
        notes: fields.notes ?? null,
        link: fields.link ?? null,
        linkLabel: fields.linkLabel ?? null,
        area: fields.area ?? null,
      });
      newTaskId = res.taskId;
      reportFalseNegative({
        gmailMessageId: messageId,
        reasonCategory: 'manual_add',
        reasonText: `Manually added: "${fields.title}"`.slice(0, 500),
      }).catch(() => { /* best-effort tracking */ });
    } else {
      // No email context (standalone add) — Task has no counterparty, so that field
      // is dropped here by design; everything else carries over for parity.
      const res = await createTask({
        title: fields.title,
        description: fields.description,
        status: fields.status,
        estimatedMinutes: fields.estimatedMinutes,
        dueDate: fields.dueDate ?? null,
        reminderDate: fields.reminderDate ?? null,
        notes: fields.notes ?? null,
        link: fields.link ?? null,
        linkLabel: fields.linkLabel ?? null,
        category: fields.area ?? null,
      });
      newTaskId = res.id || null;
    }

    setAddingTask(false);
    setManualCp(null);

    // "Add & place…": open the reorder wheel to drop the new task at a chosen agenda #.
    // Otherwise it stays unordered in the dashboard "to order" queue — just confirm.
    if (place && newTaskId) {
      try {
        const agenda = await fetchAgenda();
        setPlacing({ taskId: newTaskId, title: fields.title, agenda });
      } catch {
        setPlacing({ taskId: newTaskId, title: fields.title, agenda: [] });
      }
    } else {
      setAddedToast(true);
      window.setTimeout(() => setAddedToast(false), 1800);
    }

    // Refresh so the newly-added accepted commitment appears in the sidebar.
    if (messageId) load(messageId);
    loadPendingActions();
  }

  // Confirm the reorder wheel: place the just-added task at agenda #position.
  async function handlePlaceConfirm(position: number) {
    if (!placing) return;
    try { await setAgendaPosition(placing.taskId, position); } catch { /* best-effort */ }
    setPlacing(null);
    setAddedToast(true);
    window.setTimeout(() => setAddedToast(false), 1800);
    // Agenda position doesn't change the needs-attention feed — thread refresh only.
    if (messageId) load(messageId);
  }

  const { redetectStatus, showRedetectPicker, setShowRedetectPicker, handleRedetect, handleMultiRedetect } =
    useRedetect({ messageId, threadIdRef, load, setState, setHasToken });

  const { replyTracking, activeTrayEntries, handleTrayConfirm, dismissReplyEntry } = useReplyChecking({
    messageId, threadIdRef, load, loadPendingActions, handlePromptConfirm,
  });

  // Load acknowledged completions on mount (persisted across reloads).
  useEffect(() => {
    chrome.storage.local.get('togi_ack_completed').then((r) => {
      const arr = r['togi_ack_completed'];
      if (Array.isArray(arr)) setAckCompleted(new Set(arr as string[]));
    });
    chrome.storage.local.get('togi_ack_reminders').then((r) => {
      const arr = r['togi_ack_reminders'];
      if (Array.isArray(arr)) setAckReminders(new Set(arr as string[]));
    });
    chrome.storage.local.get('togi_dismissed_threads').then((r) => {
      const arr = r['togi_dismissed_threads'];
      if (Array.isArray(arr)) setDismissedFeedThreads(new Set(arr as string[]));
    });
  }, []);

  // Load acknowledged "fulfilled" closures on mount (persisted across reloads).
  useEffect(() => {
    chrome.storage.local.get('togi_ack_closures').then((r) => {
      const arr = r['togi_ack_closures'];
      if (Array.isArray(arr)) setDismissedClosures(new Set(arr as string[]));
    });
  }, []);

  // Token pasted / cleared in the popup → reload the thread payload.
  useEffect(() => {
    const handler = (changes: { [key: string]: chrome.storage.StorageChange }) => {
      if ('togi_token' in changes) load(messageId);
    };
    chrome.storage.onChanged.addListener(handler);
    return () => chrome.storage.onChanged.removeListener(handler);
  }, [messageId, load]);

  // Auto-open the docked panel when suggestions OR confirm prompts arrive.
  // Depend on panelView too — it resolves async, so re-check once it's ready.
  useEffect(() => {
    // A panel Gmail already destroyed throws on open(); an exception here would
    // unmount the whole sidebar. The content script re-docks and hands us a new view.
    if (!panelView || panelView.destroyed) return;
    if (state.status === 'loaded') {
      const pending = state.suggestions.filter((s) => !s.acceptedAt && !s.dismissedAt);
      if (pending.length > 0 || state.prompts.length > 0) {
        try { panelView.open(); } catch (err) { console.warn('[Togi] panel open failed:', err); }
      }
    }
  }, [state, panelView]);

  const pendingSuggestions =
    state.status === 'loaded'
      ? state.suggestions.filter((s) => !s.acceptedAt && !s.dismissedAt && s.status !== 'completed' && s.outputClass !== 'counterparty_commitment')
      : [];
  // counterparty_commitment rows (surfaced via includeCounterparty) → "WAITING ON" cards.
  // Exclude completed counterparty WOOs — only show detected (accept-prompt) + pending/accepted (tracked).
  // Counterparty WOOs for § Waiting On Others: open ones (detected/pending) PLUS
  // recently auto-closed ones (status 'completed', kept by the backend within the
  // Undo window) so a fulfilled WOO shows as "✓ Fulfilled" instead of vanishing.
  const counterpartyWaiting =
    state.status === 'loaded'
      ? state.suggestions.filter(
          (s) =>
            s.outputClass === 'counterparty_commitment' &&
            s.status !== 'completed' &&
            !s.dismissedAt &&
            !dismissedWaiting.has(s.id)
        )
      : [];
  // Accepted (pending) user commitments — render the persistent "on your Togi
  // dashboard" card so it survives reloads (the endpoint now returns these).
  const acceptedSuggestions =
    state.status === 'loaded'
      ? state.suggestions.filter((s) => s.acceptedAt && !s.dismissedAt && s.status !== 'completed' && s.outputClass !== 'counterparty_commitment')
      : [];
  // Past-completed user commitments — hidden by default (behind the "Show completed"
  // toggle) to cut clutter. Still Undo-able within the backend's 24h window.
  const completedSuggestions =
    state.status === 'loaded'
      ? state.suggestions.filter((s) => s.status === 'completed' && !s.dismissedAt && s.outputClass !== 'counterparty_commitment')
      : [];
  // Surface the prompt count in the header/tab badge alongside detections so it
  // reflects "something is waiting for you" rather than just "this email has
  // commitments".
  const promptCount = state.status === 'loaded' ? state.prompts.length : 0;
  const suggestionCount = pendingSuggestions.length + promptCount;

  // ── NeedsAttentionFeed callbacks ────────────────────────────────────────────

  const handleFeedDecline = useCallback(
    async (prompt: CompletionPrompt, _threadId: string) => {
      // Server dismiss (POST /completion-prompt/dismiss) so the prompt stays gone
      // across reloads — pending-actions won't re-surface a dismissed (artifact, channel).
      await handlePromptDismiss(prompt);
    },
    [handlePromptDismiss],
  );

  const handleFeedConfirm = useCallback(
    async (prompt: CompletionPrompt, _threadId: string) => {
      await handlePromptConfirm(prompt);
    },
    [handlePromptConfirm]
  );

  const handleFeedAcceptWOO = useCallback(
    async (commitment: BackendCommitment, _threadId: string): Promise<string | null> => {
      const r = await acceptCommitment(commitment.id, { status: 'pending' });
      removeFromFeed(commitment.id); // accepted WOO leaves the feed — apply locally
      return r.taskId;
    },
    [removeFromFeed]
  );

  const handleFeedDeclineWOO = useCallback(
    async (commitment: BackendCommitment, _threadId: string) => {
      // Open the dismiss-with-reason dialog (same flow as the § WAITING ON OTHERS
      // section); the actual dismiss + feed refresh happen on dialog submit.
      const o = ownershipOf(commitment);
      setDismissingWoo({ id: commitment.id, title: commitment.title, project: o.project, owner: o.owner });
    },
    []
  );

  // Tracked-WOO actions (reuse existing backend flows). Complete + set-date refresh the
  // feed; draft-follow-up generates a draft that resurfaces as a FollowupDraftCard.
  const handleFeedCompleteWOO = useCallback(
    async (commitment: BackendCommitment, _threadId: string) => {
      await completeCommitment(commitment.id, { channel: 'manual' });
      removeFromFeed(commitment.id); // completed WOO leaves the feed — apply locally
    },
    [removeFromFeed]
  );

  // "Already received — pick the email": reuses the completion email picker; the pick
  // closes the WOO with reportMissed so the backend files the closure_v1 ticket.
  const handleFeedMissedWOO = useCallback((commitment: BackendCommitment) => {
    setMissedCompletionFor({ id: commitment.id, title: commitment.title, threadId: commitment.sourceThreadId ?? null });
  }, []);

  const handleFeedDraftWOO = useCallback(
    async (commitment: BackendCommitment, _threadId: string) => {
      if (!commitment.primaryContextId) return;
      try {
        await generateFollowupForContext(commitment.primaryContextId);
      } catch (e) {
        // 409 = an active draft already exists; treat as a no-op success.
        if (!(e instanceof ApiError && e.status === 409)) throw e;
      }
      // Drafts render in the thread view, not this feed — no refetch needed.
    },
    []
  );

  const handleFeedSetWOODate = useCallback(
    async (commitment: BackendCommitment, iso: string, _threadId: string) => {
      await overrideWaitingOnDate(commitment.id, iso);
      // Apply the new date locally instead of refetching the whole feed.
      setPendingActions((prev) =>
        prev.map((t) => ({
          ...t,
          openWOOs: t.openWOOs.map((c) =>
            c.id === commitment.id ? { ...c, suggestedDueDate: iso } : c
          ),
        }))
      );
    },
    [setPendingActions]
  );

  const handleFeedDismissThread = useCallback(
    (tid: string) => {
      // Store both the raw and normalized forms so the feedThreads builder can filter either.
      setDismissedFeedThreads((prev) => {
        const next = new Set(prev);
        next.add(tid);
        // Also add the normalized (backend-hex) form to catch hex/decimal mismatches.
        next.add(normalizeThreadId(tid));
        chrome.storage.local.set({ togi_dismissed_threads: [...next] });
        return next;
      });
      // Also dismiss the reply tracking entry if present.
      dismissReplyEntry(tid);
    },
    [dismissReplyEntry]
  );

  // Persist that the user has seen these auto-completed commitments, so their
  // "✓ Completed" cards don't reappear in the feed on the next reload.
  const acknowledgeCompleted = useCallback((ids: string[]) => {
    if (!ids.length) return;
    setAckCompleted((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(id));
      chrome.storage.local.set({ togi_ack_completed: [...next] });
      return next;
    });
  }, []);

  // Persist that these due-reminder ids have been acknowledged (so they don't
  // re-surface in NEEDS YOUR ATTENTION on the next poll/reload).
  const acknowledgeReminders = useCallback((ids: string[]) => {
    if (!ids.length) return;
    setAckReminders((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => next.add(id));
      chrome.storage.local.set({ togi_ack_reminders: [...next] });
      return next;
    });
  }, []);

  // Build the merged NeedsAttentionFeed data:
  //   pendingActions threads (from server) UNION SW processing entries (reply just sent),
  //   excluding the currently-open thread and locally-dismissed threads.
  //   Keyed by normalizeThreadId to prevent hex vs decimal duplicate cards.
  const feedThreads: FeedThread[] = buildFeedThreads({
    pendingActions,
    replyTracking,
    currentThreadId: threadId,
    dismissedThreads: dismissedFeedThreads,
    ackCompleted,
    ackReminders,
  });

  // ── Panel body (docked in Gmail's companion sidebar via InboxSDK) ─────────
  return (
    <>
    <SidebarDialogs
      messageId={messageId}
      threadId={threadId}
      missedCompletionFor={missedCompletionFor}
      setMissedCompletionFor={setMissedCompletionFor}
      handleMissedCompletionSelect={handleMissedCompletionSelect}
      addingTask={addingTask}
      setAddingTask={setAddingTask}
      manualCp={manualCp}
      setManualCp={setManualCp}
      handleManualAdd={handleManualAdd}
      placing={placing}
      setPlacing={setPlacing}
      handlePlaceConfirm={handlePlaceConfirm}
      showRedetectPicker={showRedetectPicker}
      setShowRedetectPicker={setShowRedetectPicker}
      handleMultiRedetect={handleMultiRedetect}
      showWOODialog={showWOODialog}
      setShowWOODialog={setShowWOODialog}
      handleWOOAdd={handleWOOAdd}
      wooDefaultDue={computeWooDefaultDue()}
      dismissingWoo={dismissingWoo}
      setDismissingWoo={setDismissingWoo}
      setDismissedWaiting={setDismissedWaiting}
      removeFromFeed={removeFromFeed}
      dismissingClosureSug={dismissingClosureSug}
      setDismissingClosureSug={setDismissingClosureSug}
      handleClosureDismiss={handleClosureDismiss}
      showWOOFalseNegDialog={showWOOFalseNegDialog}
      setShowWOOFalseNegDialog={setShowWOOFalseNegDialog}
      addedToast={addedToast}
      editingCommitment={editingCommitment}
      setEditingCommitment={setEditingCommitment}
      handleEditSubmit={handleEditSubmit}
      uiV14={uiV14}
    />
    <div
      style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        background: '#f3f4f5',
        pointerEvents: 'auto',
        fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif",
        overflow: 'hidden',
      }}
    >
          <SidebarHeader
            suggestionCount={suggestionCount}
            hasToken={hasToken}
            messageId={messageId}
            redetectStatus={redetectStatus}
            loading={state.status === 'loading'}
            onRedetect={handleRedetect}
            onRefresh={() => load(messageId)}
            onAdd={openAddDialog}
            onMinimize={() => { if (panelView && !panelView.destroyed) panelView.close(); }}
            tabs={ENABLE_CHAT ? { active: activeTab, onChange: setActiveTab } : undefined}
          />

          {/* Body */}
          {activeTab === 'chat' && hasToken && ENABLE_CHAT ? (
            <ChatPanel
              messageId={messageId}
              dealId={pendingSuggestions[0]?.dealId}
              emailSubject={
                // Use suggestion's sourceRef (email subject) as primary source,
                // fallback to extracting from Gmail DOM
                pendingSuggestions[0]?.sourceRef
                  ?? (typeof document !== 'undefined'
                    ? document.querySelector<HTMLElement>('h2[data-thread-perm-id], h2.hP')?.textContent?.trim()
                    : undefined)
                  ?? undefined
              }
            />
          ) : (
          <div style={{ flex: 1, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>

            {/* ── TOP HALF: current email ──────────────────────────────────── */}
            <div
              style={{
                flex: 1,
                overflowY: 'auto',
                overflowX: 'hidden', // a too-wide row must never give the panel a horizontal scrollbar
                padding: '12px',
                scrollbarWidth: 'thin',
                scrollbarColor: 'rgba(0,0,0,0.12) transparent',
              }}
            >
              {/* Re-detect in progress: override body with a dedicated loading state */}
              {redetectStatus === 'loading' ? (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: '48px 20px',
                    textAlign: 'center',
                    gap: 12,
                  }}
                >
                  <Wand2
                    style={{
                      width: 24,
                      height: 24,
                      color: C.violet,
                      animation: 'togi-pulse 1s ease-in-out infinite',
                    }}
                  />
                  <p style={{ margin: 0, fontSize: 13, fontWeight: 500, color: '#111' }}>
                    Re-analyzing this email…
                  </p>
                  <p style={{ margin: 0, fontSize: 11, color: '#9CA3AF', lineHeight: 1.5, maxWidth: 240 }}>
                    Running in the background — feel free to open other emails.
                    <br />
                    You'll see new suggestions here when it's done.
                  </p>
                </div>
              ) : (
              <>
              {state.status === 'no-token' && <ConnectPrompt />}

              {state.status === 'no-email' && (
                <div style={{ textAlign: 'center', padding: '48px 16px', color: C.muted2, fontSize: 13 }}>
                  <p style={{ margin: 0 }}>Select an email to see detected commitments.</p>
                  <button
                    onClick={openAddDialog}
                    style={{
                      marginTop: 14, padding: '7px 14px', fontSize: 12, fontWeight: 500,
                      color: C.violet, background: C.violetTint,
                      border: `1px solid ${C.violetTintBorder}`, borderRadius: 8, cursor: 'pointer',
                      display: 'inline-flex', alignItems: 'center', gap: 6,
                    }}
                  >
                    <Plus style={{ width: 13, height: 13 }} />
                    Add a task
                  </button>
                </div>
              )}

              {state.status === 'loading' && <LoadingSkeleton />}

              {state.status === 'error' && (
                <div style={{ textAlign: 'center', padding: '32px 16px', color: C.muted2, fontSize: 13 }}>
                  <p>{state.message}</p>
                  <button
                    onClick={() => load(messageId)}
                    style={{
                      color: C.violet,
                      background: 'none',
                      border: 'none',
                      cursor: 'pointer',
                      marginTop: 8,
                      fontSize: 12,
                      textDecoration: 'underline',
                    }}
                  >
                    Retry
                  </button>
                </div>
              )}

              {state.status === 'loaded' && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>

                  {/* Quiet stale notice: a revalidate failed (rate-limit/network) and
                      we're showing the cached payload instead of an empty sidebar. */}
                  {servingStale && (
                    <div style={{ fontSize: 10, color: '#B45309', background: 'rgba(245,158,11,0.08)', border: '1px solid rgba(245,158,11,0.25)', borderRadius: 6, padding: '4px 8px' }}>
                      Connection hiccup — showing recent data.{' '}
                      <button
                        onClick={() => load(messageId)}
                        style={{ background: 'none', border: 'none', padding: 0, color: '#B45309', textDecoration: 'underline', cursor: 'pointer', fontSize: 10 }}
                      >
                        Retry
                      </button>
                    </div>
                  )}

                  <YourCommitmentsSection
                    state={state}
                    messageId={messageId}
                    showCompleted={showCompleted}
                    onToggleCompleted={() => setShowCompleted((v) => !v)}
                    threadId={threadId}
                    load={load}
                    pendingSuggestions={pendingSuggestions}
                    acceptedSuggestions={acceptedSuggestions}
                    completedSuggestions={completedSuggestions}
                    activeTrayEntries={activeTrayEntries}
                    handlePromptConfirm={handlePromptConfirm}
                    handlePromptDismiss={handlePromptDismiss}
                    handlePromptViewed={handlePromptViewed}
                    handleTrayConfirm={handleTrayConfirm}
                    handleTrayDismiss={dismissReplyEntry}
                    handleComplete={handleComplete}
                    handleReopen={handleReopen}
                    setMissedCompletionFor={setMissedCompletionFor}
                    handleFollowupCompose={handleFollowupCompose}
                    handleFollowupMarkSent={handleFollowupMarkSent}
                    handleFollowupReject={handleFollowupReject}
                    handleFollowupSave={handleFollowupSave}
                    uiV14={uiV14}
                    me={me}
                    onEditCommitment={setEditingCommitment}
                    onOpenInApp={openInApp}
                    onPeopleChange={handlePeopleChange}
                    projects={projects}
                    detection={detection}
                    nothingNew={nothingNew}
                  />

                  <WaitingOnSection
                    counterpartyWaiting={counterpartyWaiting}
                    closures={state.closures}
                    dismissedClosures={dismissedClosures}
                    openWOODialog={openWOODialog}
                    setShowWOOFalseNegDialog={setShowWOOFalseNegDialog}
                    removeFromFeed={removeFromFeed}
                    setDismissingWoo={setDismissingWoo}
                    setMissedCompletionFor={setMissedCompletionFor}
                    handleClosureConfirm={handleClosureConfirm}
                    setDismissingClosureSug={setDismissingClosureSug}
                    handleClosureReopen={handleClosureReopen}
                    handleClosureAck={handleClosureAck}
                    handleClosureEdit={handleClosureEdit}
                    uiV14={uiV14}
                    me={me}
                    onCompleteWOO={(c) => handleFeedCompleteWOO(c, c.sourceThreadId ?? '')}
                    onDraftWOO={(c) => handleFeedDraftWOO(c, c.sourceThreadId ?? '')}
                    onSetWOODate={(c, iso) => handleFeedSetWOODate(c, iso, c.sourceThreadId ?? '')}
                    onOpenInApp={openInApp}
                    onPeopleChange={handlePeopleChange}
                    projects={projects}
                    threadId={threadId}
                    detection={detection}
                    nothingNew={nothingNew}
                  />

                </div>
              )}
              </>
              )}
            </div>

            {/* ── DIVIDER ──────────────────────────────────────────────── */}
            <div style={{ height: 1, background: C.border, flexShrink: 0 }} />

            {/* ── BOTTOM HALF: needs your attention (other emails) ─────── */}
            <div
              style={{
                flex: 1,
                overflowY: 'auto',
                overflowX: 'hidden',
                scrollbarWidth: 'thin',
                scrollbarColor: 'rgba(0,0,0,0.12) transparent',
              }}
            >
              <div style={{
                padding: '8px 12px 4px 12px',
                fontSize: 11,
                fontWeight: 600,
                color: C.muted,
                letterSpacing: '0.05em',
                textTransform: 'uppercase',
                flexShrink: 0,
              }}>
                Needs Your Attention
              </div>
              <NeedsAttentionFeed
                threads={feedThreads}
                onConfirm={handleFeedConfirm}
                onAcceptWOO={handleFeedAcceptWOO}
                onDeclineWOO={handleFeedDeclineWOO}
                onCompleteWOO={handleFeedCompleteWOO}
                onMissedWOO={handleFeedMissedWOO}
                onDraftWOO={handleFeedDraftWOO}
                onSetWOODate={handleFeedSetWOODate}
                onOpenInApp={(taskId) => chrome.runtime.sendMessage({ type: 'OPEN_TOGI', task: taskId })}
                onDismissThread={handleFeedDismissThread}
                onAckCompleted={acknowledgeCompleted}
                onAckReminder={acknowledgeReminders}
                onDeclinePrompt={handleFeedDecline}
                uiV14={uiV14}
                me={me}
              />
            </div>

          </div>
          )}
    </div>
    </>
  );
}

