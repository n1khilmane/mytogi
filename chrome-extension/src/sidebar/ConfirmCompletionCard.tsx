/**
 * ConfirmCompletionCard — V1 Completion Detection.
 *
 * Surfaces a medium-confidence Ch2/Ch3 classifier hit as a confirm prompt.
 * The user can:
 *   - Confirm: commitment is closed via the same /complete endpoint used by
 *     the manual Done button. The closure event is attributed to the original
 *     channel (outbound_match / inbound_implicit) for analytics.
 *   - Dismiss: the (artifactId, channel) pair is permanently suppressed so
 *     re-scans of the same email won't re-fire the prompt.
 *
 * Renders attached under its commitment card (or standalone in the feed). One
 * card per pending prompt. Violet-tint grammar from the v14 tokens.
 */
import { useState, useEffect } from 'react';
import { CheckCircle2, X, Mail, Sparkles } from 'lucide-react';
import type { CompletionPrompt, DismissPayload } from '../lib/api';
import { DismissReasonDialog } from './DismissReasonDialog';
import { Btn, Pill } from './ui/primitives';
import { C, R } from './ui/tokens';

interface Props {
  prompt: CompletionPrompt;
  /** True when the underlying commitment is already accepted (on the Togi
   *  dashboard); false when it's merely a suggestion not yet added. */
  isParentAccepted?: boolean;
  /** Server call: POST /complete with channel + confidence + artifactId */
  onConfirm: () => Promise<void>;
  /** Server call: POST /completion-prompt/dismiss with artifactId + channel +
   *  optional reason ("why isn't this complete?"). */
  onDismiss: (payload?: DismissPayload) => Promise<void>;
  /** Fire-and-forget: POST /completion-prompt/view (idempotent) */
  onViewed: () => Promise<void>;
  /** Scroll Gmail to the email that triggered this completion (artifactId). */
  onJumpToEmail?: () => void;
}

const CHANNEL_LABEL: Record<CompletionPrompt['channel'], string> = {
  outbound_match: 'Your reply may have completed this',
  inbound_implicit: 'A reply suggests this is done',
};

/** Navigate the Gmail tab to the thread the commitment was originally detected in. */
function openThreadHash(threadId?: string | null) {
  if (!threadId) return;
  try { window.location.hash = `#all/${threadId}`; } catch { /* not in Gmail */ }
}

/** Compact M/D for the "detected" provenance line. */
function fmtShortDate(iso?: string | null): string {
  if (!iso) return '';
  try { const d = new Date(iso); return `${d.getMonth() + 1}/${d.getDate()}`; } catch { return ''; }
}

export function ConfirmCompletionCard({ prompt, isParentAccepted = false, onConfirm, onDismiss, onViewed, onJumpToEmail }: Props) {
  const [busy, setBusy] = useState<'idle' | 'confirming' | 'dismissing'>('idle');
  const [hidden, setHidden] = useState(false);
  const [showReason, setShowReason] = useState(false);

  // Fire the viewed beacon exactly once per card mount. The server endpoint is
  // idempotent so a duplicate from a re-render is harmless, but we still gate
  // locally to avoid unnecessary network chatter.
  useEffect(() => {
    let cancelled = false;
    onViewed().catch(() => { /* tracking only */ });
    return () => { cancelled = true; void cancelled; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (hidden) return null;

  async function handleConfirm() {
    if (busy !== 'idle') return;
    setBusy('confirming');
    try {
      await onConfirm();
      setHidden(true);
    } finally {
      setBusy('idle');
    }
  }

  // "No" opens a skippable reason dialog ("why isn't this complete?") instead of
  // silently suppressing. Skip inside the dialog => onDismiss(undefined).
  async function submitDismiss(payload?: DismissPayload) {
    if (busy !== 'idle') return;
    setBusy('dismissing');
    try {
      await onDismiss(payload);
      setShowReason(false);
      setHidden(true);
    } finally {
      setBusy('idle');
    }
  }

  const confidencePct = Math.round(prompt.confidence * 100);
  const canJump = Boolean(prompt.artifactId && onJumpToEmail);
  const isBusy = busy !== 'idle';

  return (
    <div
      style={{
        background: C.violetTint, border: `1px solid ${C.violetTintBorder}`, borderRadius: R.card,
        padding: '8px 12px 6px', marginBottom: 8,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
        <Sparkles size={13} color={C.violet} strokeWidth={1.75} style={{ flexShrink: 0 }} />
        <p style={{ flex: 1, fontSize: 11, color: C.violetText, fontWeight: 500, margin: 0, lineHeight: 1.4 }}>
          {prompt.senderRole === 'third_party' ? `${prompt.completedBy ?? 'Someone else'} may have handled this` : CHANNEL_LABEL[prompt.channel]}
          <span style={{ color: C.muted2, fontWeight: 400, marginLeft: 6 }}>· {confidencePct}%</span>
        </p>
        <Pill label={isParentAccepted ? 'In your tasks' : 'Suggested'} color={isParentAccepted ? C.greenText : C.violet}
          border={isParentAccepted ? C.greenBorder : C.violetDash} size={20} />
        {canJump && (
          <button onClick={onJumpToEmail} title="Go to the email that completed this"
            style={{ background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: C.violet, display: 'flex', flexShrink: 0 }}>
            <Mail size={13} />
          </button>
        )}
      </div>

      <p style={{ fontSize: 13, fontWeight: 500, color: C.text, margin: '0 0 2px 0', lineHeight: 1.35 }}>
        {prompt.commitmentTitle}
      </p>

      {/* Provenance — "where this came from" so the prompt is verifiable, not alien. */}
      {(prompt.commitmentSourceSubject || prompt.commitmentCreatedAt || prompt.commitmentSourceThreadId) && (
        <p style={{ fontSize: 10, color: C.muted2, margin: '0 0 6px 0', lineHeight: 1.4 }}>
          From{prompt.commitmentSourceSubject ? ` "${prompt.commitmentSourceSubject}"` : ' an earlier email'}
          {prompt.commitmentCreatedAt ? ` · detected ${fmtShortDate(prompt.commitmentCreatedAt)}` : ''}
          {prompt.commitmentSourceThreadId && (
            <button onClick={() => openThreadHash(prompt.commitmentSourceThreadId)} title="Open the thread where Togi detected this commitment"
              style={{ marginLeft: 6, background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: C.violet, fontSize: 10, textDecoration: 'underline' }}>
              View original
            </button>
          )}
        </p>
      )}

      {prompt.reasoning && (
        <p style={{ fontSize: 11, color: C.text2, margin: '0 0 8px 0', lineHeight: 1.45 }}>
          {prompt.reasoning}
        </p>
      )}

      {prompt.coverage === 'partial' && (
        <p style={{ fontSize: 11, color: C.amberText, background: '#fffbeb', border: `1px solid ${C.amberBorder}`, borderRadius: 4, padding: '4px 6px', margin: '0 0 8px 0' }}>
          Partial — not all parts of the commitment may be done. Confirm only if it's fully complete.
        </p>
      )}

      <div style={{ display: 'flex', alignItems: 'center', gap: 2 }}>
        <Btn tone="muted" icon={<X size={12} color={C.muted2} />} label="No" title="No — leave it open" disabled={isBusy} onClick={() => setShowReason(true)} />
        <span style={{ flex: 1 }} />
        <Btn tone="primary" icon={<CheckCircle2 size={12} color={C.white} />} label="Yes, complete" title="Confirm completion" disabled={isBusy} onClick={handleConfirm} />
      </div>

      {showReason && (
        <DismissReasonDialog
          variant="completion"
          suggestionTitle={prompt.commitmentTitle}
          submitLabel="Submit"
          onSubmit={submitDismiss}
          onCancel={() => setShowReason(false)}
        />
      )}
    </div>
  );
}
