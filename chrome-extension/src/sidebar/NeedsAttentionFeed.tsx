/**
 * NeedsAttentionFeed — bottom half of the 50/50 sidebar.
 *
 * Shows one card per email (other than the currently-open thread) that has:
 *   - pending completion prompts (ConfirmCompletionCard)
 *   - auto-completed commitments (✓ row, auto-removes after ~4s if no WOOs pending)
 *   - detected counterparty WOOs (accept / decline — the v14 CommitmentCard when the
 *     togi_ui_v14 flag is on, else the legacy WaitingOnCard)
 *   - or is still being processed (reply just sent, "Checking…" strip)
 *
 * Cap 5 visible threads + "+N more". Sort most-recent first.
 * Inline styles only (Shadow DOM; no Tailwind).
 */
import { useEffect, useState } from 'react';
import { X, ArrowUpRight, CheckCircle2, ExternalLink, Bell } from 'lucide-react';
import type { CompletionPrompt, BackendCommitment } from '../lib/api';
import { ConfirmCompletionCard } from './ConfirmCompletionCard';
import { WaitingOnCard } from './WaitingOnCard';
import { CommitmentCard } from './cards/CommitmentCard';
import { CheckingStrip } from './cards/CheckingStrip';
import { cardKey } from './cards/model';
import type { Me } from './cards/model';
import { ownershipOf } from '../lib/ownership';
import { companyFromEmailOrDomain } from '../lib/org';
import { C, R, SHADOW } from './ui/tokens';

const MAX_VISIBLE = 5;

export interface FeedThread {
  threadId: string;
  /** Shown in the card header */
  subject?: string | null;
  /** ISO-ish "last action" timestamp for sorting */
  lastActionAt?: string | number | null;
  completionPrompts: CompletionPrompt[];
  openWOOs: BackendCommitment[];
  autoCompleted: BackendCommitment[];
  /** Commitments whose in-app reminder time has passed (fire here) */
  reminders: BackendCommitment[];
  /** True when a reply was just sent and the backend hasn't finished scanning */
  processing?: boolean;
}

interface Props {
  threads: FeedThread[];
  onConfirm: (prompt: CompletionPrompt, threadId: string) => Promise<void>;
  onAcceptWOO: (commitment: BackendCommitment, threadId: string) => Promise<string | null>;
  onDeclineWOO: (commitment: BackendCommitment, threadId: string) => Promise<void>;
  /** Tracked-WOO actions (available once a WOO is accepted). */
  onCompleteWOO: (commitment: BackendCommitment, threadId: string) => Promise<void>;
  /** "Already received — pick the email": opens the picker for this WOO's thread. */
  onMissedWOO: (commitment: BackendCommitment) => void;
  onDraftWOO: (commitment: BackendCommitment, threadId: string) => Promise<void>;
  onSetWOODate: (commitment: BackendCommitment, iso: string, threadId: string) => Promise<void>;
  onOpenInApp: (taskId: string) => void;
  onDismissThread: (threadId: string) => void;
  /** Persist that these auto-completed commitment ids have been seen (so they
   *  don't reappear on the next reload). */
  onAckCompleted: (ids: string[]) => void;
  /** Persist that these reminder commitment ids have been acknowledged. */
  onAckReminder: (ids: string[]) => void;
  /** Decline a completion prompt — server dismiss so it doesn't reappear on reload. */
  onDeclinePrompt: (prompt: CompletionPrompt, threadId: string) => Promise<void>;
  /** Rollout 06: render WOO items as the v14 card. */
  uiV14?: boolean;
  me?: Me | null;
}

function fmtDue(iso?: string | null): string | undefined {
  if (!iso) return undefined;
  const d = new Date(iso);
  return isNaN(d.getTime()) ? undefined : d.toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' });
}

function fmtDealValue(v?: number | null): string | undefined {
  if (v == null || !Number.isFinite(v) || v <= 0) return undefined;
  if (v >= 1_000_000) { const m = v / 1_000_000; return `$${m % 1 === 0 ? m.toFixed(0) : m.toFixed(1)}M`; }
  if (v >= 1_000) return `$${Math.round(v / 1_000)}K`;
  return `$${Math.round(v)}`;
}

function waitingCounterparty(c: BackendCommitment): string | undefined {
  const org = companyFromEmailOrDomain(c.counterpartyEmailOrDomain);
  const contact = (c.counterpartyName ?? '').trim();
  const s = [...new Set([org, contact].filter(Boolean))].join(' · ') || (c.dealName ?? '').trim();
  return s || undefined;
}

/** Derive a display header from the thread's subject / commitment sourceRef / counterparty. */
function threadHeader(t: FeedThread): string {
  if (t.subject) return t.subject;
  // Fall back to a commitment's sourceRef (email subject from backend)
  const firstPromptRef = t.completionPrompts[0];
  if (firstPromptRef && (firstPromptRef as CompletionPrompt & { sourceRef?: string }).sourceRef) {
    return (firstPromptRef as CompletionPrompt & { sourceRef?: string }).sourceRef!;
  }
  const firstWOO = t.openWOOs[0] ?? t.autoCompleted[0];
  if (firstWOO?.sourceRef) return firstWOO.sourceRef;
  // Fall back to counterparty of the first WOO
  if (firstWOO) {
    const cp = waitingCounterparty(firstWOO);
    if (cp) return cp;
  }
  return 'Email thread';
}

const ICON_BTN: React.CSSProperties = { background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: C.icon, display: 'flex', alignItems: 'center', flexShrink: 0 };

function ThreadCard({
  thread,
  onConfirm,
  onAcceptWOO,
  onDeclineWOO,
  onCompleteWOO,
  onMissedWOO,
  onDraftWOO,
  onSetWOODate,
  onOpenInApp,
  onDismissThread,
  onAckCompleted,
  onAckReminder,
  onDeclinePrompt,
  uiV14,
  me,
}: {
  thread: FeedThread;
  onConfirm: (prompt: CompletionPrompt) => Promise<void>;
  onAcceptWOO: (commitment: BackendCommitment) => Promise<string | null>;
  onDeclineWOO: (commitment: BackendCommitment) => Promise<void>;
  onCompleteWOO: (commitment: BackendCommitment) => Promise<void>;
  onMissedWOO: (commitment: BackendCommitment) => void;
  onDraftWOO: (commitment: BackendCommitment) => Promise<void>;
  onSetWOODate: (commitment: BackendCommitment, iso: string) => Promise<void>;
  onOpenInApp: (taskId: string) => void;
  onDismissThread: () => void;
  onAckCompleted: (ids: string[]) => void;
  onAckReminder: (ids: string[]) => void;
  onDeclinePrompt: (prompt: CompletionPrompt) => Promise<void>;
  uiV14: boolean;
  me: Me | null;
}) {
  const [completedVisible, setCompletedVisible] = useState(true);
  const ackCompleted = () => onAckCompleted(thread.autoCompleted.map((c) => c.id));

  const isProcessing =
    !!thread.processing &&
    thread.completionPrompts.length === 0 &&
    thread.autoCompleted.length === 0 &&
    thread.openWOOs.length === 0 &&
    thread.reminders.length === 0;

  const hasContent =
    thread.completionPrompts.length > 0 ||
    thread.autoCompleted.length > 0 ||
    thread.openWOOs.length > 0 ||
    thread.reminders.length > 0;

  // Auto-dismiss "empty" (processing=false, no content) after 6 s.
  const isEmpty = !thread.processing && !hasContent;
  useEffect(() => {
    if (!isEmpty) return;
    const t = setTimeout(onDismissThread, 6000);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isEmpty]);

  // Auto-remove completed-only cards after ~4s when no pending WOOs/confirms remain.
  // "Completed-only" = has autoCompleted but no openWOOs and no confirmPrompts.
  const isCompletedOnly =
    !thread.processing &&
    thread.autoCompleted.length > 0 &&
    thread.openWOOs.length === 0 &&
    thread.completionPrompts.length === 0 &&
    thread.reminders.length === 0;
  useEffect(() => {
    if (!isCompletedOnly) return;
    // Fade out after 3s, then acknowledge at 4s so it doesn't reappear on reload.
    const fadeTimer = setTimeout(() => setCompletedVisible(false), 3000);
    const dismissTimer = setTimeout(ackCompleted, 4000);
    return () => { clearTimeout(fadeTimer); clearTimeout(dismissTimer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isCompletedOnly]);

  return (
    <div
      style={{
        borderRadius: R.card,
        border: `1px solid ${C.border}`,
        background: C.white,
        boxShadow: SHADOW,
        padding: '8px 10px',
        marginBottom: 8,
        transition: 'opacity 0.8s ease, transform 0.8s ease',
        opacity: isCompletedOnly && !completedVisible ? 0 : 1,
        transform: isCompletedOnly && !completedVisible ? 'scale(0.97)' : 'scale(1)',
      }}
    >
      {/* Card header */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6, gap: 6 }}>
        <span
          style={{ fontSize: 11, fontWeight: 600, color: C.text3, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}
          title={threadHeader(thread)}
        >
          {threadHeader(thread)}
        </span>
        <button onClick={() => { window.location.hash = `#all/${thread.threadId}`; }} title="Open this email in Gmail" style={ICON_BTN}>
          <ExternalLink size={13} />
        </button>
        <button onClick={isCompletedOnly ? ackCompleted : onDismissThread} title="Dismiss" style={ICON_BTN}>
          <X size={13} />
        </button>
      </div>

      {/* Processing state */}
      {isProcessing && <CheckingStrip kind="checking" detail="your last reply" />}

      {/* Empty terminal state */}
      {isEmpty && <CheckingStrip kind="nothing" detail="nothing left to action here" />}

      {/* Due reminders (in-app) — fire here in NEEDS YOUR ATTENTION when their time passes. */}
      {thread.reminders.map((r) => (
        <div
          key={`rem-${r.id}`}
          style={{
            display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
            background: C.violetTint, border: `1px solid ${C.violetTintBorder}`, borderRadius: R.card, marginBottom: 6,
          }}
        >
          <Bell size={13} color={C.violet} strokeWidth={1.75} style={{ flexShrink: 0 }} />
          <span style={{ flex: 1, fontSize: 12, fontWeight: 500, color: C.text, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {r.title}
          </span>
          <span style={{ fontSize: 10, color: C.violetText, fontWeight: 500, flexShrink: 0 }}>Reminder</span>
          <button onClick={() => onAckReminder([r.id])} title="Dismiss reminder" style={ICON_BTN}>
            <X size={13} />
          </button>
        </div>
      ))}

      {/* Completion confirm prompts — drop any whose commitment already auto-completed
          (defensive dedup so one record never shows as both "confirm?" and "✓ completed"). */}
      {thread.completionPrompts
        .filter((prompt) => !thread.autoCompleted.some((c) => c.id === prompt.commitmentId))
        .map((prompt) => (
        <ConfirmCompletionCard
          key={prompt.eventId}
          prompt={prompt}
          onConfirm={() => onConfirm(prompt)}
          onDismiss={() => onDeclinePrompt(prompt)}
          onViewed={async () => { /* no view tracking in feed */ }}
        />
      ))}

      {/* Auto-completed items */}
      {thread.autoCompleted.map((c) => (
        <div
          key={c.id}
          style={{
            display: 'flex', alignItems: 'center', gap: 8, padding: '6px 10px',
            background: C.greenFill, border: `1px solid ${C.greenBorder}`, borderRadius: R.card, marginBottom: 6,
          }}
        >
          <CheckCircle2 size={13} color={C.green} strokeWidth={1.75} style={{ flexShrink: 0 }} />
          <span style={{ flex: 1, fontSize: 12, fontWeight: 500, color: C.text, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {c.title}
          </span>
          <span style={{ fontSize: 10, color: C.greenText, fontWeight: 500, flexShrink: 0 }}>Completed</span>
          {c.taskId && (
            <button onClick={() => onOpenInApp(c.taskId!)} title="Open in Togi" style={ICON_BTN}>
              <ArrowUpRight size={13} />
            </button>
          )}
        </div>
      ))}

      {/* Open WOO items — accept/decline; richer metadata + tracked actions on accept */}
      {thread.openWOOs.map((c) => uiV14 ? (
        <div key={c.id} style={{ marginBottom: 6 }}>
          <CommitmentCard
            key={cardKey(c)}
            c={c}
            me={me}
            threadId={c.sourceThreadId ?? thread.threadId}
            onAccept={async (overrides) => {
              const taskId = await onAcceptWOO({ ...c, title: overrides?.title || c.title });
              return { taskId };
            }}
            onDismiss={() => onDeclineWOO(c)}
            onComplete={c.acceptedAt ? async () => { await onCompleteWOO(c); return null; } : undefined}
            onMissedCompletion={c.sourceThreadId ? () => onMissedWOO(c) : undefined}
            onNudge={c.acceptedAt && c.primaryContextId ? () => onDraftWOO(c) : undefined}
            onSetDate={async (d) => { if (d) await onSetWOODate(c, d); }}
            onOpenInApp={(taskId) => { if (taskId) onOpenInApp(taskId); }}
          />
        </div>
      ) : (
        <WaitingOnCard
          key={c.id}
          mode="accept-prompt"
          actionTitle={c.title}
          counterparty={waitingCounterparty(c)}
          dueText={fmtDue(c.suggestedDueDate)}
          dealValue={fmtDealValue(c.dealValue)}
          reasoning={c.detectionReasoning}
          threadId={c.sourceThreadId}
          dueDateIso={c.suggestedDueDate}
          onAccept={async ({ title }) => {
            return onAcceptWOO({ ...c, title: title || c.title });
          }}
          onDismiss={() => onDeclineWOO(c)}
          onComplete={() => onCompleteWOO(c)}
          onMissedCompletion={c.sourceThreadId ? () => onMissedWOO(c) : undefined}
          onDraft={() => onDraftWOO(c)}
          onSetDate={(iso) => onSetWOODate(c, iso)}
          ownership={ownershipOf(c)}
        />
      ))}
    </div>
  );
}

export function NeedsAttentionFeed({
  threads,
  onConfirm,
  onAcceptWOO,
  onDeclineWOO,
  onCompleteWOO,
  onMissedWOO,
  onDraftWOO,
  onSetWOODate,
  onOpenInApp,
  onDismissThread,
  onAckCompleted,
  onAckReminder,
  onDeclinePrompt,
  uiV14 = false,
  me = null,
}: Props) {
  if (threads.length === 0) {
    return (
      <div style={{ textAlign: 'center', padding: '20px 16px', color: C.muted2, fontSize: 12 }}>
        No pending actions from other emails.
      </div>
    );
  }

  // Sort most-recent first using lastActionAt; fall back to array order (already most-recent first from caller).
  const sorted = [...threads].sort((a, b) => {
    const ta = a.lastActionAt ? new Date(a.lastActionAt).getTime() : 0;
    const tb = b.lastActionAt ? new Date(b.lastActionAt).getTime() : 0;
    return tb - ta;
  });

  const visible = sorted.slice(0, MAX_VISIBLE);
  const hiddenCount = sorted.length - visible.length;

  return (
    <div style={{ padding: '8px 12px 12px 12px' }}>
      {visible.map((thread) => (
        <ThreadCard
          key={thread.threadId}
          thread={thread}
          onConfirm={(prompt) => onConfirm(prompt, thread.threadId)}
          onAcceptWOO={(c) => onAcceptWOO(c, thread.threadId)}
          onDeclineWOO={(c) => onDeclineWOO(c, thread.threadId)}
          onCompleteWOO={(c) => onCompleteWOO(c, thread.threadId)}
          onMissedWOO={onMissedWOO}
          onDraftWOO={(c) => onDraftWOO(c, thread.threadId)}
          onSetWOODate={(c, iso) => onSetWOODate(c, iso, thread.threadId)}
          onOpenInApp={onOpenInApp}
          onDismissThread={() => onDismissThread(thread.threadId)}
          onAckCompleted={onAckCompleted}
          onAckReminder={onAckReminder}
          onDeclinePrompt={(prompt) => onDeclinePrompt(prompt, thread.threadId)}
          uiV14={uiV14}
          me={me}
        />
      ))}
      {hiddenCount > 0 && (
        <div style={{ marginTop: 4, fontSize: 11, color: C.muted2, textAlign: 'center' }}>
          +{hiddenCount} more
        </div>
      )}
    </div>
  );
}
