/**
 * SelectEmailDialog — pick the email that completed a commitment.
 *
 * Used by the "Togi should've detected this completed" flow on open commitment
 * cards. Lists the messages of the currently-open Gmail thread (via
 * fetchThreadMessages) and returns the chosen Gmail message id to the caller,
 * which then completes the commitment referencing that email + logs a
 * missed-completion feedback signal.
 *
 * Shares the outside-click-inert overlay convention with DismissReasonDialog:
 * clicking the backdrop never closes, so a mis-click can't abandon the pick.
 */
import { useEffect, useState } from 'react';
import { Mail } from 'lucide-react';
import { DialogButton, Modal } from './ui/Modal';
import { fetchThreadMessages, type ThreadMessageSummary } from '../lib/api';

interface Props {
  threadId: string;
  commitmentTitle?: string;
  onSelect: (messageId: string) => Promise<void> | void;
  onCancel: () => void;
}

function fmtDate(iso: string): string {
  const d = new Date(iso);
  if (isNaN(d.getTime())) return '';
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

export function SelectEmailDialog({ threadId, commitmentTitle = '', onSelect, onCancel }: Props) {
  const [messages, setMessages] = useState<ThreadMessageSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchThreadMessages(threadId)
      .then((msgs) => { if (!cancelled) setMessages(msgs); })
      .catch((e) => { if (!cancelled) setError(e?.message || 'Could not load thread messages.'); });
    return () => { cancelled = true; };
  }, [threadId]);

  // Escape closes only when nothing is picked yet (mirror DismissReasonDialog).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape' && !selected) onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel, selected]);

  async function handleConfirm() {
    if (!selected || submitting) return;
    setSubmitting(true);
    try {
      await onSelect(selected);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title="Which email completed this?"
      subtitle={commitmentTitle ? (commitmentTitle.length > 60 ? `${commitmentTitle.slice(0, 60)}…` : commitmentTitle) : undefined}
      onClose={onCancel}
      closeOnBackdrop={false}
      width={340}
      scroll
      footer={
        <>
          <DialogButton onClick={onCancel} disabled={submitting}>Cancel</DialogButton>
          <DialogButton tone="green" onClick={handleConfirm} disabled={!selected || submitting}>Mark complete</DialogButton>
        </>
      }
    >
        <div style={{ marginTop: 10, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 4, minHeight: 60 }}>
          {error && <p style={{ fontSize: 12, color: '#b91c1c', margin: 0 }}>{error}</p>}
          {!error && messages === null && (
            <p style={{ fontSize: 12, color: '#9ca3af', margin: 0 }}>Loading messages…</p>
          )}
          {!error && messages !== null && messages.length === 0 && (
            <p style={{ fontSize: 12, color: '#9ca3af', margin: 0 }}>No messages found in this thread.</p>
          )}
          {(messages ?? []).map((msg) => (
            <label
              key={msg.id}
              style={{
                display: 'flex', alignItems: 'flex-start', gap: 8, padding: '7px 8px', borderRadius: 6, cursor: 'pointer',
                background: selected === msg.id ? 'rgba(16,185,129,0.08)' : 'transparent',
                border: selected === msg.id ? '1px solid rgba(16,185,129,0.4)' : '1px solid transparent',
              }}
            >
              <input
                type="radio"
                name="source-email"
                checked={selected === msg.id}
                onChange={() => setSelected(msg.id)}
                style={{ margin: '2px 0 0 0' }}
              />
              <span style={{ minWidth: 0 }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 12, color: '#111', fontWeight: 500 }}>
                  <Mail style={{ width: 11, height: 11, color: '#9ca3af', flexShrink: 0 }} />
                  {msg.senderName || msg.senderEmail || 'Unknown'}
                  <span style={{ color: '#9ca3af', fontWeight: 400 }}>· {fmtDate(msg.receivedAt)}</span>
                </span>
                {msg.snippet && (
                  <span style={{ display: 'block', fontSize: 11, color: '#6b7280', marginTop: 2, lineHeight: 1.35, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {msg.snippet}
                  </span>
                )}
              </span>
            </label>
          ))}
        </div>

    </Modal>
  );
}
