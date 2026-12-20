import { useEffect, useState } from 'react';
import { DialogButton, Modal } from './ui/Modal';
import { AREAS, C } from './ui/tokens';
import type { CreateTaskStatus } from '../lib/api';

export interface AddCommitmentFields {
  title: string;
  description?: string | null;
  status?: CreateTaskStatus;
  estimatedMinutes?: number | null;
  counterpartyName?: string | null;
  counterpartyEmailOrDomain?: string | null;
  dueDate?: string | null;
  reminderDate?: string | null;
  notes?: string | null;
  link?: string | null;
  linkLabel?: string | null;
  area?: string | null;
}

interface Props {
  /** 'add' (default) creates a commitment; 'edit' (v14 cards) saves the editable
   *  fields of an existing one — counterparty / status / area are not shown. */
  mode?: 'add' | 'edit';
  /** Seed values for edit mode. */
  initial?: Partial<AddCommitmentFields>;
  /** Pre-filled counterparty (from the email's sender), editable. */
  defaultCounterpartyName?: string | null;
  defaultCounterpartyEmail?: string | null;
  // `place` = after creating, open the reorder wheel to drop it at a chosen agenda #
  // (vs. landing unordered in the dashboard "to order" queue).
  onSubmit: (fields: AddCommitmentFields, place: boolean) => Promise<void>;
  onCancel: () => void;
}

const STATUS_OPTIONS: { value: CreateTaskStatus; label: string }[] = [
  { value: 'not_categorized', label: 'Not Categorized' },
  { value: 'needs_attention', label: 'Needs Attention' },
  { value: 'pending', label: 'Pending' },
  { value: 'scheduled', label: 'Scheduled' },
];

// --- inline styles on the UI v4 tokens (web composer look) ---
const LABEL: React.CSSProperties = { display: 'block', fontSize: 12, fontWeight: 500, color: C.text2, marginBottom: 4 };
const FIELD: React.CSSProperties = {
  width: '100%', padding: '7px 10px', fontSize: 13, color: C.text,
  border: `1px solid ${C.border}`, borderRadius: 8, fontFamily: 'inherit', boxSizing: 'border-box', background: C.white,
};
const HELP: React.CSSProperties = { margin: '6px 0 0 0', fontSize: 11, color: C.muted2 };

export function AddTaskDialog({ mode = 'add', initial, defaultCounterpartyName, defaultCounterpartyEmail, onSubmit, onCancel }: Props) {
  const [title, setTitle] = useState(initial?.title ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [status, setStatus] = useState<CreateTaskStatus>(initial?.status ?? 'not_categorized');
  const [estimatedMinutes, setEstimatedMinutes] = useState<string>(initial?.estimatedMinutes != null ? String(initial.estimatedMinutes) : '');
  const [dueDate, setDueDate] = useState((initial?.dueDate ?? '').slice(0, 10));
  const [reminderDate, setReminderDate] = useState((initial?.reminderDate ?? '').slice(0, 10));
  const [cpName, setCpName] = useState(initial?.counterpartyName ?? defaultCounterpartyName ?? '');
  const [cpEmail, setCpEmail] = useState(initial?.counterpartyEmailOrDomain ?? defaultCounterpartyEmail ?? '');
  const [area, setArea] = useState(initial?.area ?? '');
  const [link, setLink] = useState(initial?.link ?? '');
  const [linkLabel, setLinkLabel] = useState(initial?.linkLabel ?? '');
  const [notes, setNotes] = useState(initial?.notes ?? '');
  const [showMore, setShowMore] = useState(mode === 'edit');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // The sender is resolved async after the dialog opens — fill blanks when it lands,
  // without clobbering anything the user has already typed.
  useEffect(() => {
    if (defaultCounterpartyName) setCpName((v) => v || defaultCounterpartyName);
  }, [defaultCounterpartyName]);
  useEffect(() => {
    if (defaultCounterpartyEmail) setCpEmail((v) => v || defaultCounterpartyEmail);
  }, [defaultCounterpartyEmail]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onCancel();
    }
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onCancel]);

  const canSubmit = title.trim().length > 0 && !submitting;

  async function handleSubmit(place: boolean) {
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      const minutesNum = estimatedMinutes.trim() ? parseInt(estimatedMinutes, 10) : null;
      const linkTrimmed = link.trim();
      await onSubmit({
        title: title.trim(),
        description: description.trim() || null,
        status,
        estimatedMinutes: Number.isFinite(minutesNum as number) ? (minutesNum as number) : null,
        counterpartyName: cpName.trim() || null,
        counterpartyEmailOrDomain: cpEmail.trim() || null,
        dueDate: dueDate || null,
        reminderDate: reminderDate || null,
        area: area || null,
        link: linkTrimmed || null,
        linkLabel: linkTrimmed ? (linkLabel.trim() || null) : null,
        notes: notes.trim() || null,
      }, place);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to add commitment');
      setSubmitting(false);
    }
  }

  return (
    <Modal
      title={mode === 'edit' ? 'Edit commitment' : 'Add New Task'}
      subtitle={mode === 'edit' ? 'Edits are saved; the card stays suggested until you accept it.' : 'Attached to this email and tracked like a detected commitment.'}
      onClose={onCancel}
      width={460}
      scroll
      bodyStyle={{ display: 'flex', flexDirection: 'column', gap: 16, paddingTop: 8, paddingBottom: 8 }}
      footer={
        <>
          <DialogButton onClick={onCancel} disabled={submitting}>Cancel</DialogButton>
          {mode === 'add' && (
            <DialogButton onClick={() => handleSubmit(true)} disabled={!canSubmit}>Add &amp; place…</DialogButton>
          )}
          <DialogButton tone="primary" onClick={() => handleSubmit(false)} disabled={!canSubmit}>
            {submitting ? (mode === 'edit' ? 'Saving…' : 'Adding…') : (mode === 'edit' ? 'Save' : 'Add Task')}
          </DialogButton>
        </>
      }
    >
          {/* Title */}
          <label style={{ display: 'block' }}>
            <span style={LABEL}>Title</span>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="What needs to be done?"
              autoFocus
              style={FIELD}
            />
          </label>

          {/* Owed to (counterparty) — pre-filled from the email's sender, editable */}
          {mode === 'add' && (
          <div>
            <span style={LABEL}>Owed to</span>
            <input
              value={cpName}
              onChange={(e) => setCpName(e.target.value)}
              placeholder="Name (e.g. Sylvain Bossé)"
              style={FIELD}
            />
            <input
              value={cpEmail}
              onChange={(e) => setCpEmail(e.target.value)}
              placeholder="email or domain"
              style={{ ...FIELD, marginTop: 8 }}
            />
          </div>
          )}

          {/* Where (area = commercial domain, same list as the web composer) + Due */}
          <div style={{ display: 'flex', gap: 12 }}>
            {mode === 'add' && (
              <label style={{ flex: 1 }}>
                <span style={LABEL}>Where</span>
                <select value={area} onChange={(e) => setArea(e.target.value)} style={FIELD}>
                  <option value="">None</option>
                  {AREAS.map((a) => (
                    <option key={a} value={a}>{a}</option>
                  ))}
                </select>
              </label>
            )}
            <label style={{ flex: 1 }}>
              <span style={LABEL}>Due</span>
              <input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} style={FIELD} />
            </label>
          </div>

          {mode === 'add' && (
            <button
              type="button"
              onClick={() => setShowMore((v) => !v)}
              style={{ alignSelf: 'flex-start', background: 'none', border: 'none', padding: 0, cursor: 'pointer', fontSize: 12, color: C.violetText }}
            >
              {showMore ? 'Fewer options' : 'More options'}
            </button>
          )}

          {showMore && (
            <>
              <label style={{ display: 'block' }}>
                <span style={LABEL}>Description (optional)</span>
                <textarea
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Add more details..."
                  rows={2}
                  style={{ ...FIELD, resize: 'vertical' }}
                />
              </label>

              {mode === 'add' && (
                <label style={{ display: 'block' }}>
                  <span style={LABEL}>Status</span>
                  <select value={status} onChange={(e) => setStatus(e.target.value as CreateTaskStatus)} style={FIELD}>
                    {STATUS_OPTIONS.map((s) => (
                      <option key={s.value} value={s.value}>{s.label}</option>
                    ))}
                  </select>
                </label>
              )}

              <div style={{ display: 'flex', gap: 12 }}>
                <label style={{ flex: 1 }}>
                  <span style={LABEL}>Time estimate (min)</span>
                  <input
                    type="number" min={1}
                    value={estimatedMinutes}
                    onChange={(e) => setEstimatedMinutes(e.target.value)}
                    placeholder="e.g., 30"
                    style={FIELD}
                  />
                </label>
                <label style={{ flex: 1 }}>
                  <span style={LABEL}>Reminder</span>
                  <input type="date" value={reminderDate} onChange={(e) => setReminderDate(e.target.value)} style={FIELD} />
                  <p style={HELP}>Shown in-app when due.</p>
                </label>
              </div>

              <label style={{ display: 'block' }}>
                <span style={LABEL}>Link (optional)</span>
                <input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://…" style={FIELD} />
              </label>

              {link.trim() && (
                <label style={{ display: 'block' }}>
                  <span style={LABEL}>Link label (optional)</span>
                  <input value={linkLabel} onChange={(e) => setLinkLabel(e.target.value)} placeholder="e.g., HubSpot record" style={FIELD} />
                </label>
              )}

              <label style={{ display: 'block' }}>
                <span style={LABEL}>Notes (optional)</span>
                <textarea
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Any extra context…"
                  rows={2}
                  style={{ ...FIELD, resize: 'vertical' }}
                />
              </label>
            </>
          )}

          {error && <p style={{ margin: 0, fontSize: 12, color: C.red }}>{error}</p>}
    </Modal>
  );
}
