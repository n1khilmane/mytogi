import { useEffect, useState } from 'react';
import { DialogButton, Modal } from './ui/Modal';
import type { DismissPayload } from '../lib/api';

type DismissVariant = 'commitment' | 'woo' | 'closure-suggestion' | 'completion' | 'undo';

interface Props {
  suggestionTitle?: string;
  /** Swaps the reason set + heading. 'commitment' (default) = user commitment,
   *  'woo' = waiting-on-others, 'closure-suggestion' = a proposed WOO closure,
   *  'completion' = "No" on a completion confirm-prompt (why isn't it done),
   *  'undo' = why a completion was undone. */
  variant?: DismissVariant;
  /** Overrides the primary button label (default 'Dismiss'). */
  submitLabel?: string;
  /** WOO variant only: current project / project owner, shown as editable
   *  "correct if wrong" fields. Changed values ride along as correctedProject /
   *  correctedOwner (ticket before→after + detection cache override). */
  defaultProject?: string | null;
  defaultOwner?: string | null;
  onSubmit: (payload?: DismissPayload) => Promise<void> | void;
  onCancel: () => void;
}

// Commitment dismiss reasons — deliberately only three. Dropped: "already done"
// (use edit/complete instead), "too vague", "duplicate" (merge handles it),
// "no_dev_attention" (that's the plain trash click now — see SuggestionCard).
const REASONS: { value: string; label: string }[] = [
  { value: 'not_a_commitment', label: 'Not a commitment' },
  { value: 'spam', label: 'Spam / promotional' },
  { value: 'not_mine', label: 'Wrong owner' },
];

const WOO_REASONS: { value: string; label: string }[] = [
  { value: 'not_a_woo', label: 'Not a waiting-on (misdetected)' },
  { value: 'wrong_person', label: 'Wrong person / actor' },
  { value: 'already_received', label: 'Already received / resolved' },
  { value: 'im_the_one_who_owes', label: "I'm the one who owes this" },
  { value: 'wrong_date', label: 'Wrong date' },
  { value: 'no_longer_relevant', label: 'No longer relevant' },
  { value: 'no_dev_attention', label: 'Just clearing it — nothing to fix' },
  { value: 'other', label: 'Other' },
];

const CLOSURE_SUGGESTION_REASONS: { value: string; label: string }[] = [
  { value: 'closure_wrong_match', label: 'Not related to this dependency' },
  { value: 'closure_still_open', label: 'Dependency still open' },
  { value: 'other', label: 'Other' },
];

const COMPLETION_REASONS: { value: string; label: string }[] = [
  { value: 'not_done_yet', label: 'Not done yet' },
  { value: 'partly_done', label: 'Only partly done' },
  { value: 'wrong_commitment', label: 'Wrong commitment' },
  { value: 'wrong_email', label: "This email doesn't complete it" },
  { value: 'other', label: 'Other' },
];

const UNDO_REASONS: { value: string; label: string }[] = [
  { value: 'not_actually_done', label: 'Not actually done' },
  { value: 'wrong_commitment', label: 'Wrong commitment' },
  { value: 'premature', label: 'Marked done too early' },
  { value: 'other', label: 'Other' },
];

const VARIANT_HEADING: Record<DismissVariant, string> = {
  commitment: 'Why dismiss?',
  woo: "Why isn't this a waiting-on?",
  'closure-suggestion': "Why isn't this a match?",
  completion: "Why isn't this complete?",
  undo: 'Why undo this completion?',
};

export function DismissReasonDialog({
  suggestionTitle = '', variant = 'commitment', submitLabel, defaultProject, defaultOwner, onSubmit, onCancel,
}: Props) {
  const reasons =
    variant === 'woo' ? WOO_REASONS
    : variant === 'closure-suggestion' ? CLOSURE_SUGGESTION_REASONS
    : variant === 'completion' ? COMPLETION_REASONS
    : variant === 'undo' ? UNDO_REASONS
    : REASONS;
  const heading = VARIANT_HEADING[variant];
  const [reason, setReason] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [project, setProject] = useState(defaultProject ?? '');
  const [owner, setOwner] = useState(defaultOwner ?? '');
  const [submitting, setSubmitting] = useState(false);
  const projectChanged = variant === 'woo' && project.trim() !== (defaultProject ?? '').trim() && project.trim() !== '';
  const ownerChanged = variant === 'woo' && owner.trim() !== (defaultOwner ?? '').trim() && owner.trim() !== '';

  // Escape closes only when nothing has been entered yet — so an accidental
  // Escape can't discard an in-progress draft. With a draft, exit is explicit
  // (X / Skip / Dismiss). Outside-click never closes (see overlay below).
  const hasDraft = reason !== null || text.trim().length > 0 || projectChanged || ownerChanged;
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape' && !hasDraft) onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel, hasDraft]);

  async function handleSubmit() {
    if (submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({
        reasonCategory: reason ?? undefined,
        reasonText: text.trim() || undefined,
        correctedProject: projectChanged ? project.trim() : undefined,
        correctedOwner: ownerChanged ? owner.trim() : undefined,
      });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSkip() {
    if (submitting) return;
    setSubmitting(true);
    try {
      await onSubmit(undefined);
    } finally {
      setSubmitting(false);
    }
  }

  // Intentionally no backdrop-to-dismiss: clicking outside must NOT exit, so an
  // accidental click never discards typed feedback.
  return (
    <Modal
      title={heading}
      subtitle={suggestionTitle ? (suggestionTitle.length > 60 ? `${suggestionTitle.slice(0, 60)}…` : suggestionTitle) : undefined}
      onClose={onCancel}
      closeOnBackdrop={false}
      closeOnEsc={false}
      footer={
        <>
          <DialogButton onClick={handleSkip} disabled={submitting}>Skip</DialogButton>
          <DialogButton tone="primary" onClick={handleSubmit} disabled={submitting}>{submitLabel ?? 'Dismiss'}</DialogButton>
        </>
      }
    >
        <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 4 }}>
          {reasons.map((r) => (
            <label
              key={r.value}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '6px 8px',
                borderRadius: 6,
                cursor: 'pointer',
                background: reason === r.value ? 'rgba(109,40,217,0.08)' : 'transparent',
                border: reason === r.value ? '1px solid rgba(109,40,217,0.4)' : '1px solid transparent',
              }}
            >
              <input
                type="radio"
                name="dismiss-reason"
                value={r.value}
                checked={reason === r.value}
                onChange={() => setReason(r.value)}
                style={{ margin: 0 }}
              />
              <span style={{ fontSize: 12, color: '#111' }}>{r.label}</span>
            </label>
          ))}
        </div>

        <textarea
          value={text}
          onChange={(e) => setText(e.target.value.slice(0, 500))}
          placeholder="Optional: what went wrong?"
          rows={2}
          style={{
            width: '100%',
            marginTop: 10,
            padding: 8,
            fontSize: 12,
            border: '1px solid #e5e7eb',
            borderRadius: 6,
            resize: 'vertical',
            fontFamily: 'inherit',
            boxSizing: 'border-box',
          }}
        />
        <p style={{ margin: '2px 0 0 0', fontSize: 10, color: '#9ca3af', textAlign: 'right' }}>{text.length}/500</p>

        {variant === 'woo' && (
          <div style={{ marginTop: 8, paddingTop: 8, borderTop: '1px solid #f1f5f9' }}>
            <p style={{ margin: '0 0 6px 0', fontSize: 11, color: '#6b7280' }}>
              Togi's read of this — correct it if wrong:
            </p>
            {([['Project', project, setProject], ['Project owner', owner, setOwner]] as const).map(([label, val, set]) => (
              <label key={label} style={{ display: 'block', marginTop: 6 }}>
                <span style={{ fontSize: 11, fontWeight: 500, color: '#374151' }}>{label}</span>
                <input
                  value={val}
                  onChange={(e) => set(e.target.value.slice(0, 120))}
                  placeholder={label === 'Project' ? 'e.g. Acme rollout' : 'name or email — "me" if it\'s you'}
                  style={{
                    width: '100%', marginTop: 3, padding: '6px 8px', fontSize: 12,
                    border: '1px solid #e5e7eb', borderRadius: 6, fontFamily: 'inherit', boxSizing: 'border-box',
                  }}
                />
              </label>
            ))}
            {ownerChanged && (
              <p style={{ margin: '6px 0 0 0', fontSize: 10, color: reason === 'wrong_person' ? '#b45309' : '#9ca3af', lineHeight: 1.4 }}>
                {reason === 'wrong_person'
                  ? `Togi will stop suggesting waiting-ons from ${owner.trim()}${project.trim() ? ` on ${project.trim()}` : ''} for 90 days.`
                  : 'Saved to the feedback ticket only. Pick "Wrong person / actor" to also stop future waiting-ons from this owner.'}
              </p>
            )}
          </div>
        )}

    </Modal>
  );
}
