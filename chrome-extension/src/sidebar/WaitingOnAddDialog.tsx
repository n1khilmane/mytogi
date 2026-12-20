/**
 * WaitingOnAddDialog — manual "I'm waiting on someone" entry.
 * Creates a standalone counterparty_commitment + Awaiting task.
 * Modelled on AddTaskDialog; inline styles only (Shadow DOM).
 */
import { useEffect, useState } from 'react';
import { DialogButton, Modal } from './ui/Modal';
import { fetchThreadMessages, type ThreadMessageSummary } from '../lib/api';

export interface WaitingOnAddFields {
  title: string;
  counterpartyName: string;
  counterpartyEmail: string;
  dueDate: string;
  /** The email that should have triggered this waiting-on (picked in the dialog). */
  messageId?: string;
}

function fmtMsgDate(iso: string): string {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '' : d.toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' });
}

interface Props {
  onSubmit: (fields: WaitingOnAddFields) => Promise<void>;
  onCancel: () => void;
  /** Pre-filled from the open email's sender (editable). */
  defaultCounterpartyName?: string | null;
  defaultCounterpartyEmail?: string | null;
  /** Pre-filled due date (yyyy-mm-dd) from the user's default-due setting (editable/removable). */
  defaultDueDate?: string | null;
  /** Open thread — drives the "which email should have triggered this?" picker. */
  threadId?: string | null;
  /** Picker default (the open message); falls back to the newest message. */
  defaultMessageId?: string | null;
}


export function WaitingOnAddDialog({
  onSubmit, onCancel, defaultCounterpartyName, defaultCounterpartyEmail, defaultDueDate,
  threadId, defaultMessageId,
}: Props) {
  const [title, setTitle] = useState('');
  const [counterpartyName, setCounterpartyName] = useState(defaultCounterpartyName ?? '');
  const [counterpartyEmail, setCounterpartyEmail] = useState(defaultCounterpartyEmail ?? '');
  const [dueDate, setDueDate] = useState(defaultDueDate ?? '');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Which email should have triggered this waiting-on. Loaded from the open thread,
  // defaults to the open message. Picking one re-fills Who from that message: the
  // recipient when YOU sent it, else the sender. Rides along as messageId so the
  // backend files the missed-detection ticket against the right email.
  const [messages, setMessages] = useState<ThreadMessageSummary[]>([]);
  const [messageId, setMessageId] = useState<string>(defaultMessageId ?? '');
  // Once the user has typed into Who, a late thread fetch or a re-pick must not overwrite it.
  const [whoDirty, setWhoDirty] = useState(false);
  function applyMessage(m: ThreadMessageSummary) {
    setMessageId(m.id);
    if (whoDirty) return;
    const who = m.isFromUser
      ? { name: m.toName || m.toEmail || '', email: m.toEmail || '' }
      : { name: m.senderName || m.senderEmail || '', email: m.senderEmail || '' };
    setCounterpartyName(who.name);
    setCounterpartyEmail(who.email);
  }
  useEffect(() => {
    if (!threadId) return;
    let cancelled = false;
    fetchThreadMessages(threadId)
      .then((msgs) => {
        if (cancelled || msgs.length === 0) return;
        setMessages(msgs);
        const pick = msgs.find((m) => m.id === defaultMessageId) ?? msgs[msgs.length - 1];
        applyMessage(pick);
      })
      .catch(() => { /* no picker — the user types Who by hand */ });
    return () => { cancelled = true; };
  }, [threadId, defaultMessageId]);

  // Fill-if-empty when the suggested values resolve after mount (mirrors AddTaskDialog).
  useEffect(() => {
    if (defaultCounterpartyName) setCounterpartyName((v) => v || defaultCounterpartyName);
  }, [defaultCounterpartyName]);
  useEffect(() => {
    if (defaultCounterpartyEmail) setCounterpartyEmail((v) => v || defaultCounterpartyEmail);
  }, [defaultCounterpartyEmail]);
  useEffect(() => {
    if (defaultDueDate) setDueDate((v) => v || defaultDueDate);
  }, [defaultDueDate]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const canSubmit = title.trim().length > 0 && !submitting;

  async function handleSubmit() {
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      await onSubmit({
        title: title.trim(),
        counterpartyName: counterpartyName.trim(),
        counterpartyEmail: counterpartyEmail.trim(),
        dueDate: dueDate.trim(),
        messageId: messageId || undefined,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create waiting-on entry');
      setSubmitting(false);
    }
  }

  // Backdrop click intentionally does NOT close — avoids losing a half-typed entry.
  return (
    <Modal
      title="Track a waiting-on"
      subtitle="Creates an Awaiting entry on your dashboard."
      onClose={onCancel}
      closeOnBackdrop={false}
      width={340}
      scroll
      footer={
        <>
          <DialogButton onClick={onCancel} disabled={submitting}>Cancel</DialogButton>
          <DialogButton tone="primary" onClick={handleSubmit} disabled={!canSubmit}>{submitting ? 'Saving…' : 'Track it'}</DialogButton>
        </>
      }
    >
        {/* Which email — only when the thread loaded */}
        {messages.length > 0 && (
          <label style={{ display: 'block', marginTop: 12 }}>
            <span style={{ fontSize: 11, fontWeight: 500, color: '#374151' }}>Email that should have triggered this</span>
            <select
              value={messageId}
              onChange={(e) => { const m = messages.find((x) => x.id === e.target.value); if (m) applyMessage(m); }}
              style={{
                width: '100%', marginTop: 4, padding: 8, fontSize: 12, border: '1px solid #e5e7eb',
                borderRadius: 6, fontFamily: 'inherit', boxSizing: 'border-box', background: 'white',
              }}
            >
              {messages.map((m) => (
                <option key={m.id} value={m.id}>
                  {fmtMsgDate(m.receivedAt)} · {m.isFromUser ? `you → ${m.toName || m.toEmail || '?'}` : (m.senderName || m.senderEmail)} · {m.subject || '(no subject)'}
                </option>
              ))}
            </select>
          </label>
        )}

        {/* What */}
        <label style={{ display: 'block', marginTop: 12 }}>
          <span style={{ fontSize: 11, fontWeight: 500, color: '#374151' }}>What you're waiting on *</span>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. review the proposal"
            autoFocus
            style={{
              width: '100%',
              marginTop: 4,
              padding: 8,
              fontSize: 12,
              border: '1px solid #e5e7eb',
              borderRadius: 6,
              fontFamily: 'inherit',
              boxSizing: 'border-box',
            }}
          />
        </label>

        {/* Who */}
        <label style={{ display: 'block', marginTop: 10 }}>
          <span style={{ fontSize: 11, fontWeight: 500, color: '#374151' }}>Who</span>
          <span style={{ fontSize: 10, color: '#9ca3af', marginLeft: 6 }}>
            auto-filled from the selected email (the recipient when you sent it) — the card shows “Who · what”, so no need to repeat the name above
          </span>
          <input
            value={counterpartyName}
            onChange={(e) => { setWhoDirty(true); setCounterpartyName(e.target.value); }}
            placeholder="Name (e.g. Sarah Chen)"
            style={{
              width: '100%',
              marginTop: 4,
              padding: 8,
              fontSize: 12,
              border: '1px solid #e5e7eb',
              borderRadius: 6,
              fontFamily: 'inherit',
              boxSizing: 'border-box',
            }}
          />
          <input
            value={counterpartyEmail}
            onChange={(e) => { setWhoDirty(true); setCounterpartyEmail(e.target.value); }}
            placeholder="email or domain"
            style={{
              width: '100%',
              marginTop: 4,
              padding: 8,
              fontSize: 12,
              border: '1px solid #e5e7eb',
              borderRadius: 6,
              fontFamily: 'inherit',
              boxSizing: 'border-box',
            }}
          />
        </label>

        {/* Due date */}
        <label style={{ display: 'block', marginTop: 10 }}>
          <span style={{ fontSize: 11, fontWeight: 500, color: '#374151' }}>Due date (optional)</span>
          <input
            type="date"
            value={dueDate}
            onChange={(e) => setDueDate(e.target.value)}
            style={{
              width: '100%',
              marginTop: 4,
              padding: 8,
              fontSize: 12,
              border: '1px solid #e5e7eb',
              borderRadius: 6,
              fontFamily: 'inherit',
              boxSizing: 'border-box',
            }}
          />
        </label>

        {error && (
          <p style={{ margin: '8px 0 0 0', fontSize: 11, color: '#dc2626' }}>{error}</p>
        )}

    </Modal>
  );
}
