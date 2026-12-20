/**
 * CounterpartyClosureCard — Counterparty Commitment Completion Detection (Spec 4).
 *
 * Renders a counterparty-dependency closure in the Gmail overlay. Two variants:
 *   - 'suggestion'  → status=closure_pending_review (low closure_confidence):
 *                     "Possible closure detected" with Confirm / Dismiss (violet tint).
 *   - 'fulfilled'   → recently auto-closed (high), within the Undo Window:
 *                     the v14 completed-card grammar (green tint) with Reopen.
 *
 * Closure fires only on Confirm for suggestions; high-confidence closes are already
 * applied and offer Reopen.
 */
import { useState } from 'react';
import { CheckCircle2, X, RotateCcw, Pencil, Check, Sparkles } from 'lucide-react';
import type { CounterpartyClosureRecord } from '../lib/api';
import { Btn } from './ui/primitives';
import { C, R, SHADOW } from './ui/tokens';

interface Props {
  record: CounterpartyClosureRecord;
  variant: 'suggestion' | 'fulfilled';
  onConfirm: () => Promise<void>;
  onDismiss: () => Promise<void>;
  onReopen: () => Promise<void>;
  onEdit?: (fields: { title: string; description: string }) => Promise<void>;
}

const FIELD: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', fontSize: 12, padding: '4px 6px', borderRadius: R.chip,
  border: `1px solid ${C.border}`, fontFamily: 'inherit', color: C.text, outline: 'none',
};

export function CounterpartyClosureCard({ record, variant, onConfirm, onDismiss, onReopen, onEdit }: Props) {
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [editing, setEditing] = useState(false);
  const [savedTitle, setSavedTitle] = useState<string | null>(null);
  const [savedDesc, setSavedDesc] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDesc, setEditDesc] = useState('');
  if (hidden) return null;

  const actor = record.actor_name || record.actor_email_or_domain || 'the counterparty';
  const isFulfilled = variant === 'fulfilled';
  const displayTitle = savedTitle ?? record.title ?? record.description ?? '';
  const displayDesc = savedDesc ?? record.description ?? '';

  async function run(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
      setHidden(true);
    } finally {
      setBusy(false);
    }
  }

  function openEdit() {
    setEditTitle(displayTitle);
    setEditDesc(displayDesc);
    setEditing(true);
  }

  async function saveEdit() {
    if (!onEdit || busy) return;
    const t = editTitle.trim();
    if (!t) return;
    setBusy(true);
    try {
      await onEdit({ title: t, description: editDesc.trim() });
      setSavedTitle(t);
      setSavedDesc(editDesc.trim());
      setEditing(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      style={{
        background: isFulfilled ? C.greenFill : C.white,
        border: `1px solid ${isFulfilled ? C.greenBorder : C.violetTintBorder}`,
        borderRadius: R.card, boxShadow: SHADOW, padding: '10px 12px', marginBottom: 10,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
        {isFulfilled
          ? <CheckCircle2 size={14} color={C.green} strokeWidth={1.75} style={{ flexShrink: 0 }} />
          : <Sparkles size={13} color={C.violet} strokeWidth={1.75} style={{ flexShrink: 0 }} />}
        <p style={{ flex: 1, fontSize: 11, color: isFulfilled ? C.greenText : C.violet, fontWeight: 500, margin: 0, lineHeight: 1.4 }}>
          {isFulfilled ? 'Fulfilled' : 'Possible closure'}
          {record.closure_confidence != null && (
            <span style={{ color: C.muted2, fontWeight: 400, marginLeft: 6 }}>
              · {Math.round(record.closure_confidence * 100)}% confidence
            </span>
          )}
        </p>
      </div>

      {editing ? (
        <div style={{ marginBottom: 8 }}>
          <input value={editTitle} onChange={(e) => setEditTitle(e.target.value)} placeholder="What they committed to"
            onKeyDown={(e) => e.stopPropagation()} style={{ ...FIELD, fontSize: 13, fontWeight: 500, marginBottom: 5 }} />
          <textarea value={editDesc} onChange={(e) => setEditDesc(e.target.value)} placeholder="Details (optional)" rows={2}
            onKeyDown={(e) => e.stopPropagation()} style={{ ...FIELD, resize: 'vertical' }} />
          <div style={{ display: 'flex', gap: 4, marginTop: 6 }}>
            <Btn tone="primary" icon={<Check size={12} color={C.white} />} label="Save" disabled={busy} onClick={saveEdit} />
            <Btn label="Cancel" disabled={busy} onClick={() => setEditing(false)} />
          </div>
        </div>
      ) : (
        <>
          <p style={{ fontSize: 14, fontWeight: 500, color: C.text, margin: '0 0 4px 0', lineHeight: 1.35 }}>
            {displayTitle}
          </p>
          <p style={{ fontSize: 12, color: C.text2, margin: '0 0 8px 0' }}>
            Waiting on {actor}
          </p>
        </>
      )}

      {record.fulfilling_evidence && (
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, margin: '0 0 8px 0' }}>
          <Sparkles size={13} color={C.violet} strokeWidth={1.75} style={{ flex: 'none', marginTop: 2 }} />
          <p style={{ fontSize: 12, color: C.text2, margin: 0, lineHeight: 1.45 }}>
            {isFulfilled ? 'Closed from' : 'From'} {actor}'s reply — “{record.fulfilling_evidence}”
          </p>
        </div>
      )}

      {!editing && (
      <div style={{ display: 'flex', gap: 2, borderTop: `1px solid ${C.border}`, paddingTop: 6, marginTop: 2 }}>
        {isFulfilled ? (
          <>
            <Btn icon={<RotateCcw size={12} color={C.text2} />} label="Reopen" title="Reopen — this wasn't actually fulfilled" disabled={busy} onClick={() => run(onReopen)} />
            {onEdit && <Btn icon={<Pencil size={12} color={C.text2} />} label="Edit" title="Edit what they committed to" disabled={busy} onClick={openEdit} />}
            <span style={{ flex: 1 }} />
            <Btn tone="muted" icon={<X size={12} color={C.muted2} />} label="Dismiss" title="Dismiss — stop showing this" disabled={busy} onClick={() => run(onDismiss)} />
          </>
        ) : (
          <>
            <Btn tone="muted" icon={<X size={12} color={C.muted2} />} label="Dismiss" title="Dismiss — leave it open" disabled={busy} onClick={() => run(onDismiss)} />
            <span style={{ flex: 1 }} />
            <Btn tone="primary" icon={<CheckCircle2 size={12} color={C.white} />} label="Confirm" title="Confirm — this dependency is done" disabled={busy} onClick={() => run(onConfirm)} />
          </>
        )}
      </div>
      )}
    </div>
  );
}
