import { useEffect, useState } from 'react';
import { Wand2 } from 'lucide-react';
import { DialogButton, Modal } from './ui/Modal';
import { fetchThreadMessages, ApiError, type ThreadMessageSummary } from '../lib/api';

interface Props {
  threadId: string;
  currentMessageId: string | null;
  onCancel: () => void;
  onSubmit: (selectedIds: string[]) => Promise<void>;
}

function relativeTime(iso: string): string {
  const now = Date.now();
  const t = new Date(iso).getTime();
  if (!Number.isFinite(t)) return '';
  const sec = Math.max(1, Math.floor((now - t) / 1000));
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const day = Math.floor(hr / 24);
  if (day < 7) return `${day}d ago`;
  return new Date(iso).toLocaleDateString();
}

function shortenSender(name: string, email: string): string {
  if (name && name !== email) return name;
  if (email) return email;
  return 'Unknown';
}

export function RedetectThreadDialog({ threadId, currentMessageId, onCancel, onSubmit }: Props) {
  const [messages, setMessages] = useState<ThreadMessageSummary[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel]);

  useEffect(() => {
    let cancelled = false;
    fetchThreadMessages(threadId)
      .then((rows) => {
        if (cancelled) return;
        setMessages(rows);
        // Default-select all
        setSelected(new Set(rows.map((r) => r.id)));
      })
      .catch((e) => {
        if (cancelled) return;
        setLoadError(e instanceof ApiError ? e.message : 'Failed to load thread');
      });
    return () => { cancelled = true; };
  }, [threadId]);

  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function selectAll() {
    if (!messages) return;
    setSelected(new Set(messages.map((m) => m.id)));
  }

  function clearAll() {
    setSelected(new Set());
  }

  async function handleSubmit() {
    if (selected.size === 0 || submitting) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      await onSubmit(Array.from(selected));
    } catch (e) {
      setSubmitError(e instanceof Error ? e.message : 'Re-detect failed');
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title="Re-detect tasks in thread"
      subtitle="Pick the emails to re-run AI detection on."
      onClose={onCancel}
      width={380}
      scroll
      footer={
        <>
          <DialogButton onClick={onCancel} disabled={submitting}>Cancel</DialogButton>
          <DialogButton tone="primary" onClick={handleSubmit} disabled={selected.size === 0 || submitting}>
            <Wand2 style={{ width: 12, height: 12 }} />
            {submitting ? 'Running…' : `Re-detect ${selected.size}`}
          </DialogButton>
        </>
      }
    >
        {loadError && (
          <p style={{ margin: '12px 0 0 0', fontSize: 12, color: '#dc2626' }}>{loadError}</p>
        )}

        {!loadError && messages === null && (
          <p style={{ margin: '12px 0 0 0', fontSize: 12, color: '#6b7280' }}>Loading thread…</p>
        )}

        {messages && messages.length > 0 && (
          <>
            <div style={{
              display: 'flex', justifyContent: 'space-between', alignItems: 'center',
              marginTop: 12, fontSize: 11, color: '#6b7280',
            }}>
              <span>{selected.size} of {messages.length} selected</span>
              <span>
                <button
                  onClick={selectAll}
                  style={{
                    background: 'none', border: 'none', padding: 0,
                    color: '#6d28d9', fontSize: 11, cursor: 'pointer', marginRight: 8,
                  }}
                >
                  All
                </button>
                <button
                  onClick={clearAll}
                  style={{
                    background: 'none', border: 'none', padding: 0,
                    color: '#6d28d9', fontSize: 11, cursor: 'pointer',
                  }}
                >
                  None
                </button>
              </span>
            </div>

            <div style={{
              marginTop: 6,
              flex: 1,
              overflowY: 'auto',
              border: '1px solid #e5e7eb',
              borderRadius: 6,
            }}>
              {messages.map((m, i) => {
                const isCurrent = currentMessageId === m.id;
                return (
                  <label
                    key={m.id}
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 8,
                      padding: '8px 10px',
                      borderBottom: i < messages.length - 1 ? '1px solid #f3f4f6' : 'none',
                      cursor: 'pointer',
                      background: isCurrent ? 'rgba(109,40,217,0.04)' : 'transparent',
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={selected.has(m.id)}
                      onChange={() => toggle(m.id)}
                      style={{ margin: '2px 0 0 0', accentColor: '#6d28d9', flexShrink: 0 }}
                    />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                        <span style={{
                          fontSize: 12, fontWeight: 600, color: '#111',
                          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
                        }}>
                          {shortenSender(m.senderName, m.senderEmail)}
                        </span>
                        <span style={{ fontSize: 10, color: '#9ca3af', flexShrink: 0 }}>
                          {relativeTime(m.receivedAt)}
                        </span>
                      </div>
                      {m.snippet && (
                        <p style={{
                          margin: '2px 0 0 0',
                          fontSize: 11,
                          color: '#6b7280',
                          whiteSpace: 'nowrap',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          lineHeight: 1.4,
                        }}>
                          {m.snippet}
                        </p>
                      )}
                    </div>
                  </label>
                );
              })}
            </div>
          </>
        )}

        {messages && messages.length === 0 && (
          <p style={{ margin: '12px 0 0 0', fontSize: 12, color: '#6b7280' }}>No messages found in this thread.</p>
        )}

        {submitError && (
          <p style={{ margin: '8px 0 0 0', fontSize: 11, color: '#dc2626' }}>{submitError}</p>
        )}

    </Modal>
  );
}
