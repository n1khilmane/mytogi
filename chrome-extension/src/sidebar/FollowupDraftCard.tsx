/**
 * FollowupDraftCard — Follow-up Execution (Spec 5) in the Gmail sidebar.
 *
 * Shows a generated follow-up draft for the open thread. The user can edit inline, open
 * it as a native Gmail draft (compose), mark it sent, or reject it. Amber (awaiting)
 * grammar from the v14 tokens, distinct from the violet suggestion cards.
 */
import { useState } from 'react';
import { Mail, Pencil, Send, X } from 'lucide-react';
import type { FollowupDraftRecord } from '../lib/api';
import { Btn } from './ui/primitives';
import { C, R, SHADOW } from './ui/tokens';

interface Props {
  draft: FollowupDraftRecord;
  onCompose: () => Promise<void>;
  onMarkSent: () => Promise<void>;
  onReject: (reason: string) => Promise<void>;
  onSave: (subject: string, body: string) => Promise<void>;
}

const REASONS: { key: string; label: string }[] = [
  { key: 'counterparty_responded', label: 'Already responded' },
  { key: 'followed_up_manually', label: 'I followed up' },
  { key: 'not_ready', label: 'Snooze' },
  { key: 'other', label: 'Other' },
];

const FIELD: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', fontSize: 12, padding: '4px 6px', borderRadius: R.chip,
  border: `1px solid ${C.border}`, fontFamily: 'inherit', color: C.text, outline: 'none',
};

export function FollowupDraftCard({ draft, onCompose, onMarkSent, onReject, onSave }: Props) {
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [editing, setEditing] = useState(false);
  const [showReject, setShowReject] = useState(false);
  const [subject, setSubject] = useState(draft.subject ?? '');
  const [body, setBody] = useState(draft.body ?? '');
  if (hidden) return null;

  const awaiting = draft.status === 'awaiting_mark_sent';

  async function run(fn: () => Promise<void>, hideAfter = true) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
      if (hideAfter) setHidden(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        position: 'relative', background: C.white, border: `1px solid ${C.border}`, borderRadius: R.card,
        boxShadow: SHADOW, padding: '10px 12px', marginBottom: 10,
      }}
    >
      <div style={{ position: 'absolute', left: -1, top: -1, bottom: -1, width: 3, borderRadius: '8px 0 0 8px', background: C.amber }} />
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
        <Mail size={13} color={C.amberText} strokeWidth={1.75} style={{ flexShrink: 0 }} />
        <p style={{ flex: 1, fontSize: 11, color: C.amberText, fontWeight: 500, margin: 0 }}>
          Draft ready for {draft.actor_name || draft.counterparty || 'counterparty'}
          {awaiting && <span style={{ color: C.muted2, fontWeight: 400 }}> · awaiting send</span>}
        </p>
      </div>

      {editing ? (
        <div>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="Subject" onKeyDown={(e) => e.stopPropagation()}
            style={{ ...FIELD, marginBottom: 6 }} />
          <textarea value={body} onChange={(e) => setBody(e.target.value)} onKeyDown={(e) => e.stopPropagation()}
            style={{ ...FIELD, height: 110, resize: 'vertical' }} />
          <div style={{ display: 'flex', gap: 4, marginTop: 6 }}>
            <Btn tone="primary" label="Save" disabled={busy} onClick={() => run(() => onSave(subject, body), false).then(() => setEditing(false))} />
            <Btn label="Cancel" disabled={busy} onClick={() => setEditing(false)} />
          </div>
        </div>
      ) : (
        <>
          {draft.subject && <p style={{ fontSize: 13, fontWeight: 500, color: C.text, margin: '0 0 4px 0', lineHeight: 1.35 }}>{draft.subject}</p>}
          <p style={{ fontSize: 11, color: C.text2, margin: '0 0 8px 0', whiteSpace: 'pre-line', maxHeight: 80, overflow: 'hidden', lineHeight: 1.45 }}>
            {draft.body}
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 2 }}>
            {awaiting ? (
              <Btn tone="primary" icon={<Send size={12} color={C.white} />} label="Mark sent" disabled={busy} onClick={() => run(onMarkSent)} />
            ) : (
              <Btn tone="primary" icon={<Mail size={12} color={C.white} />} label="Open in Gmail" disabled={busy}
                onClick={() => run(onCompose, false).then(() => { window.location.hash = '#drafts'; })} />
            )}
            <Btn icon={<Pencil size={12} color={C.text2} />} label="Edit" disabled={busy} onClick={() => setEditing(true)} />
            <Btn tone="muted" icon={<X size={12} color={C.muted2} />} label="Reject" disabled={busy} onClick={() => setShowReject((v) => !v)} />
          </div>
          {showReject && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 8 }}>
              {REASONS.map((r) => (
                <Btn key={r.key} tone="outline" label={r.label} disabled={busy} onClick={() => run(() => onReject(r.key))} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
