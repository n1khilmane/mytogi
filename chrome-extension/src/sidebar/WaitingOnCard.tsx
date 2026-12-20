import { useState } from 'react';
import {
  Check, ChevronDown, ChevronUp, Link as LinkIcon, Calendar, ArrowUpRight, Clock,
  Brain, Mail, PenLine, Trash2, CheckCheck,
} from 'lucide-react';
import { OwnershipInfo, type Ownership } from './OwnershipInfo';

const TOGI_PURPLE = '#7C5CFC';
const AMBER = '#F59E0B';

/** Open the Togi web app, deep-linking to a task's detail panel when an id is set. */
function openInApp(taskId?: string | null) {
  try {
    chrome.runtime.sendMessage({ type: 'OPEN_TOGI', task: taskId ?? undefined });
  } catch {
    /* not in an extension context */
  }
}

/** Navigate the Gmail tab to the associated email thread. */
function openThread(threadId?: string | null) {
  if (!threadId) return;
  try { window.location.hash = `#all/${threadId}`; } catch { /* not in Gmail */ }
}

/** ⓘ "Project & owner" line for the expanded metadata block. Hidden when the card
 *  wasn't given ownership (older call sites). */
function OwnershipLine({ ownership }: { ownership?: Ownership | null }) {
  if (ownership === undefined) return null;
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 6, fontSize: 11, color: '#64748B' }}>
      <OwnershipInfo ownership={ownership} align="left" />
      <span>
        {ownership?.project ? `Project: ${ownership.project}` : 'Project: not assessed'}
        {ownership?.owner ? ` · Owner: ${ownership.owner}` : ''}
      </span>
    </div>
  );
}

/** Brain-icon "Why" — the generated one-line rationale. Hidden when absent (older WOOs
 *  detected before rationale-capture have none; we intentionally show nothing). */
function WhyBlock({ reasoning }: { reasoning?: string | null }) {
  const [open, setOpen] = useState(false);
  if (!reasoning || !reasoning.trim()) return null;
  return (
    <div style={{ marginTop: 8 }}>
      <button
        onClick={() => setOpen((v) => !v)}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 4, background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: TOGI_PURPLE, fontSize: 11, fontWeight: 600 }}
      >
        <Brain size={12} /> Why{' '}
        {open ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
      </button>
      {open && (
        <div style={{ marginTop: 4, fontSize: 11, color: '#64748B', lineHeight: 1.45 }}>
          {reasoning}
        </div>
      )}
    </div>
  );
}

/** Open-email-thread link (calendar-adjacent metadata row). */
function ThreadLink({ threadId }: { threadId?: string | null }) {
  if (!threadId) return null;
  return (
    <button
      onClick={() => openThread(threadId)}
      title="Open the associated email thread in Gmail"
      style={{ display: 'inline-flex', alignItems: 'center', gap: 4, background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#64748B', fontSize: 11 }}
    >
      <Mail size={11} /> Email thread
    </button>
  );
}

/** Editable follow-up date (native calendar input; Shadow-DOM safe). */
function DateEditor({ valueIso, onSet }: { valueIso?: string | null; onSet?: (iso: string) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  if (!onSet) return null;
  const val = valueIso ? new Date(valueIso).toISOString().slice(0, 10) : '';
  return (
    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: '#64748B' }}>
      <Calendar size={11} /> Follow-up:
      <input
        type="date"
        defaultValue={val}
        disabled={busy}
        onChange={async (e) => {
          if (!e.target.value) return;
          setBusy(true);
          try { await onSet(e.target.value); } finally { setBusy(false); }
        }}
        style={{ fontSize: 11, border: '1px solid #CBD5E1', borderRadius: 4, padding: '1px 4px', outline: 'none' }}
      />
    </label>
  );
}

/** Composed-WOO constituents shown as read-only subtasks (mirrors SuggestionCard's block).
 *  One overarching "waiting on {X}" card now covers many sub-actions instead of N cards. */
function SubtaskList({ items }: { items?: Array<Record<string, unknown>> | null }) {
  if (!items || items.length === 0) return null;
  return (
    <div style={{ marginTop: 10, paddingTop: 8, borderTop: '0.5px solid #EDF1F6' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 4, marginBottom: 4, fontSize: 10, fontWeight: 600, color: '#94A3B8', letterSpacing: '0.06em', textTransform: 'uppercase' }}>
        <ChevronDown style={{ width: 11, height: 11 }} />
        Subtasks ({items.length})
      </div>
      {items.map((a, i) => {
        const label = (a.title as string) || (a.description as string) || '';
        if (!label) return null;
        return (
          <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, color: '#1E293B', marginTop: i > 0 ? 3 : 0 }}>
            <span style={{ width: 12, height: 12, borderRadius: '50%', border: '1.5px solid #CBD5E1', flexShrink: 0, marginTop: 2 }} />
            <span style={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{String(label)}</span>
          </div>
        );
      })}
    </div>
  );
}

interface Props {
  /** The waiting-on action, e.g. "Sarah · review proposal". Editable in accept-prompt mode. */
  actionTitle: string;
  /** "{who} · {where}" subtitle, e.g. "Sarah Chen · Acme Corp". */
  counterparty?: string;
  /** Display string for the counterparty's due date, e.g. "Fri 2/23". */
  dueText?: string;
  dealValue?: string;
  /** Generated one-line "why the user is waiting on this". */
  reasoning?: string | null;
  /** Associated Gmail thread id (for the "Email thread" link). */
  threadId?: string | null;
  /** Current follow-up date (ISO) for the editable calendar. */
  dueDateIso?: string | null;
  /** 'tracked' = tracked dependency (compact row + ↗). 'accept-prompt' = Accept?/Edit. */
  mode: 'tracked' | 'accept-prompt';
  /** Deep-link target for the ↗ arrow (a Task id). */
  taskId?: string | null;
  /** Composed-WOO constituents (subtasks). Present when compositionOrigin is composed/merged. */
  atomicRecord?: Array<Record<string, unknown>> | null;
  /** Accept handler — returns the linked Task id for the ↗ deep-link. */
  onAccept?: (fields: { title: string; counterparty?: string }) => Promise<string | null>;
  onDismiss?: () => void;
  /** Tracked-card actions (reuse existing backend flows). */
  onComplete?: () => Promise<void>;
  onDraft?: () => Promise<void>;
  onSetDate?: (iso: string) => Promise<void>;
  /** "Already received — pick the email" (tracked cards): opens the email picker;
   *  the pick closes the WOO AND files a missed-closure dev ticket. */
  onMissedCompletion?: () => void;
  /** Project + project owner for the ⓘ popover (from the backend's cached tag). */
  ownership?: Ownership | null;
}

export function WaitingOnCard({
  actionTitle, counterparty, dueText, dealValue,
  reasoning, threadId, dueDateIso, atomicRecord,
  mode, taskId, onAccept, onDismiss, onComplete, onDraft, onSetDate,
  onMissedCompletion, ownership,
}: Props) {
  const [accepted, setAccepted] = useState(mode === 'tracked');
  const [isEditing, setIsEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [actionBusy, setActionBusy] = useState<null | 'complete' | 'draft'>(null);
  const [titleVal, setTitleVal] = useState(actionTitle);
  const [cpVal, setCpVal] = useState(counterparty ?? '');
  const [localTaskId, setLocalTaskId] = useState<string | null>(taskId ?? null);

  async function handleAccept() {
    if (!onAccept || busy) return;
    setBusy(true);
    try {
      const tid = await onAccept({ title: titleVal.trim(), counterparty: cpVal.trim() || undefined });
      setLocalTaskId(tid);
      setAccepted(true);
      setIsEditing(false);
    } finally {
      setBusy(false);
    }
  }

  async function runAction(kind: 'complete' | 'draft') {
    const fn = kind === 'complete' ? onComplete : onDraft;
    if (!fn || actionBusy) return;
    setActionBusy(kind);
    try { await fn(); } finally { setActionBusy(null); }
  }

  const subtaskCount = atomicRecord?.length ?? 0;
  const hasExpandable = !!(reasoning || threadId || onSetDate || onComplete || onDraft || onDismiss || onMissedCompletion || ownership || subtaskCount > 0);

  // ── Accepted / tracked → compact row, expandable to full metadata + actions ───
  if (accepted) {
    return (
      <div>
        <div style={{ borderRadius: 12, border: '0.5px solid #e8ecf2', borderLeft: `3px solid ${AMBER}`, background: '#fff', padding: '12px 14px', boxShadow: '0 2px 12px rgba(0,0,0,0.05)' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10, minWidth: 0 }}>
            <Clock style={{ width: 16, height: 16, color: AMBER, flexShrink: 0 }} />
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: 14, fontWeight: 600, color: '#0F172A', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {titleVal}
              </div>
              {(cpVal || counterparty) && (
                <div style={{ fontSize: 11, color: '#94A3B8', marginTop: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {cpVal || counterparty}
                </div>
              )}
            </div>
            {subtaskCount > 0 && (
              <span style={{ fontSize: 10, fontWeight: 600, color: '#94A3B8', flexShrink: 0, whiteSpace: 'nowrap' }}>
                {subtaskCount} steps
              </span>
            )}
            {hasExpandable && (
              <button
                onClick={() => setExpanded((v) => !v)}
                title={expanded ? 'Collapse' : 'Show details'}
                style={{ flexShrink: 0, background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: '#94A3B8', display: 'flex', alignItems: 'center' }}
              >
                {expanded ? <ChevronUp style={{ width: 16, height: 16 }} /> : <ChevronDown style={{ width: 16, height: 16 }} />}
              </button>
            )}
            <button
              onClick={() => openInApp(localTaskId)}
              title="Open in Togi dashboard"
              style={{ flexShrink: 0, background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: '#94A3B8', display: 'flex', alignItems: 'center' }}
              onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = TOGI_PURPLE; }}
              onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#94A3B8'; }}
            >
              <ArrowUpRight style={{ width: 16, height: 16 }} />
            </button>
          </div>

          {/* Expanded metadata + actions */}
          {expanded && (
            <div style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid #EDF1F6' }}>
              <WhyBlock reasoning={reasoning} />
              <OwnershipLine ownership={ownership} />
              <SubtaskList items={atomicRecord} />
              <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap', marginTop: 8 }}>
                <ThreadLink threadId={threadId} />
                <DateEditor valueIso={dueDateIso} onSet={onSetDate} />
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginTop: 10, fontSize: 11 }}>
                {onComplete && (
                  <button
                    onClick={() => runAction('complete')}
                    disabled={actionBusy !== null}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#10B981', fontWeight: 600, background: 'none', border: 'none', cursor: actionBusy ? 'not-allowed' : 'pointer', padding: 0, fontSize: 11, opacity: actionBusy === 'complete' ? 0.6 : 1 }}
                  >
                    <Check style={{ width: 12, height: 12 }} strokeWidth={2.5} /> Mark complete
                  </button>
                )}
                {onMissedCompletion && (
                  <button
                    onClick={onMissedCompletion}
                    disabled={actionBusy !== null}
                    title="Already received? Togi missed it — pick the email that resolved this"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: '#10B981', fontWeight: 600, background: 'none', border: 'none', cursor: actionBusy ? 'not-allowed' : 'pointer', padding: 0, fontSize: 11 }}
                  >
                    <CheckCheck style={{ width: 12, height: 12 }} strokeWidth={2.5} /> Received — pick email
                  </button>
                )}
                {onDraft && (
                  <button
                    onClick={() => runAction('draft')}
                    disabled={actionBusy !== null}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: TOGI_PURPLE, fontWeight: 600, background: 'none', border: 'none', cursor: actionBusy ? 'not-allowed' : 'pointer', padding: 0, fontSize: 11, opacity: actionBusy === 'draft' ? 0.6 : 1 }}
                  >
                    <PenLine style={{ width: 12, height: 12 }} /> {actionBusy === 'draft' ? 'Drafting…' : 'Draft follow-up'}
                  </button>
                )}
                {onDismiss && (
                  <button
                    onClick={onDismiss}
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 4, marginLeft: 'auto', color: '#EF4444', background: 'none', border: 'none', cursor: 'pointer', padding: 0, fontSize: 11 }}
                  >
                    <Trash2 style={{ width: 12, height: 12 }} /> Delete
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // ── Accept-prompt → full "WAITING ON…" block ─────────────────────────────────
  return (
    <div>
      <div style={{ borderRadius: 12, border: '0.5px solid #e8ecf2', background: '#fff', padding: '14px 16px 12px 16px', boxShadow: '0 2px 12px rgba(0,0,0,0.05)' }}>
        {(counterparty || dealValue || dueText) && (
          <div style={{ borderRadius: 10, backgroundColor: 'rgba(124,92,252,0.04)', padding: '8px 10px', marginBottom: 12 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <LinkIcon size={13} style={{ color: '#94A3B8', flexShrink: 0 }} />
              {counterparty && <span style={{ fontSize: 12, fontWeight: 600, color: '#0F172A' }}>{counterparty}</span>}
              {dealValue && <span style={{ fontSize: 11, color: '#94A3B8' }}>{dealValue}</span>}
              {dueText && (
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: '#94A3B8' }}>
                  <Calendar size={11} style={{ color: '#94A3B8' }} />{dueText}
                </span>
              )}
            </div>
          </div>
        )}

        <div style={{ fontSize: 13, fontWeight: 600, color: TOGI_PURPLE, letterSpacing: '0.08em', textTransform: 'uppercase', marginBottom: 6 }}>
          Waiting on…
        </div>

        <div style={{ borderRadius: 10, background: 'white', border: `1px solid ${TOGI_PURPLE}`, padding: '10px 12px' }}>
          {isEditing ? (
            <>
              <input
                value={titleVal}
                onChange={(e) => setTitleVal(e.target.value)}
                placeholder="e.g., Sarah — review proposal"
                style={{ fontSize: 13, fontWeight: 600, color: '#0F172A', width: '100%', border: '1px solid #CBD5E1', borderRadius: 4, padding: '2px 6px', outline: 'none', boxSizing: 'border-box' }}
              />
              <input
                value={cpVal}
                onChange={(e) => setCpVal(e.target.value)}
                placeholder="who · where"
                style={{ fontSize: 11, color: '#64748B', width: '100%', border: '1px solid #CBD5E1', borderRadius: 4, padding: '2px 6px', outline: 'none', marginTop: 4, boxSizing: 'border-box' }}
              />
            </>
          ) : (
            <>
              <div style={{ fontSize: 13, fontWeight: 600, color: '#0F172A', lineHeight: 1.4 }}>
                {titleVal}
                {dueText && (
                  <span> by <span style={{ textDecoration: 'underline', textDecorationStyle: 'dotted', textUnderlineOffset: 2 }}>{dueText}</span></span>
                )}
              </div>
              {(cpVal || counterparty) && (
                <div style={{ fontSize: 11, color: '#64748B', marginTop: 2, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {cpVal || counterparty}
                </div>
              )}
            </>
          )}

          {/* Metadata: generated Why + project/owner + associated email thread. */}
          <WhyBlock reasoning={reasoning} />
          <OwnershipLine ownership={ownership} />
          {threadId && (
            <div style={{ marginTop: 8 }}>
              <ThreadLink threadId={threadId} />
            </div>
          )}
          <SubtaskList items={atomicRecord} />

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, fontSize: 11 }}>
            <button
              onClick={handleAccept}
              disabled={busy}
              style={{ display: 'inline-flex', alignItems: 'center', gap: 4, color: TOGI_PURPLE, fontWeight: 600, background: 'none', border: 'none', cursor: busy ? 'not-allowed' : 'pointer', padding: 0, fontSize: 11, opacity: busy ? 0.6 : 1 }}
            >
              <Check style={{ width: 12, height: 12 }} strokeWidth={2.5} /> {isEditing ? 'Save' : 'Accept?'}
            </button>
            <span style={{ color: '#CBD5E1' }}>·</span>
            <button
              onClick={() => setIsEditing((v) => !v)}
              style={{ color: '#64748B', background: 'none', border: 'none', cursor: 'pointer', padding: 0, fontSize: 11 }}
            >
              {isEditing ? 'Cancel' : 'Edit'}
            </button>
            {onDismiss && (
              <button
                onClick={onDismiss}
                style={{ marginLeft: 'auto', color: '#94A3B8', background: 'none', border: 'none', cursor: 'pointer', padding: 0, fontSize: 11 }}
              >
                Dismiss
              </button>
            )}
          </div>
        </div>

      </div>
    </div>
  );
}
