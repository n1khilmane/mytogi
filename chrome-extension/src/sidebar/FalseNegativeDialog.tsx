import { useEffect, useState } from 'react';
import { DialogButton, Modal } from './ui/Modal';

interface Props {
  onSubmit: (reasonCategory: string, reasonText: string) => Promise<void>;
  onCancel: () => void;
}

const WOO_REASONS: { value: string; label: string }[] = [
  { value: 'missed_woo_dependency', label: 'Missed a dependency (they owe me something)' },
  { value: 'missed_woo_wrong_counterparty', label: 'Detected the wrong counterparty' },
  { value: 'missed_woo_deadline', label: 'Missed a deadline from the other party' },
  { value: 'missed_woo_action_item', label: "Missed what I'm waiting to receive" },
  { value: 'other', label: 'Other' },
];

/** "Togi missed a waiting-on here" — the only caller is the § WAITING ON OTHERS header. */
export function FalseNegativeDialog({ onSubmit, onCancel }: Props) {
  const reasons = WOO_REASONS;
  const heading = 'What WOO did we miss?';
  const subtitle = 'Helps Togi learn which dependencies to track.';
  const [reason, setReason] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const canSubmit = !!reason && text.trim().length > 0;

  async function handleSubmit() {
    if (!canSubmit || submitting) return;
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit(reason!, text.trim());
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to submit');
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title={heading}
      subtitle={subtitle}
      onClose={onCancel}
      footer={
        <>
          <DialogButton onClick={onCancel} disabled={submitting}>Cancel</DialogButton>
          <DialogButton tone="primary" onClick={handleSubmit} disabled={!canSubmit || submitting}>{submitting ? 'Sending…' : 'Submit'}</DialogButton>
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
                name="fn-reason"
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
          placeholder="What should Togi have picked up from this email?"
          rows={3}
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

        {error && (
          <p style={{ margin: '6px 0 0 0', fontSize: 11, color: '#dc2626' }}>{error}</p>
        )}

    </Modal>
  );
}
