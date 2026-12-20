import { useState, useEffect } from 'react';
import {
  Check, CheckCheck, CheckCircle2, Pencil, Trash2, Split, ExternalLink, RotateCcw,
  Link as LinkIcon, Calendar, Bell, Mail, Brain, PenLine, ArrowUpRight, Pin,
  ChevronDown, ArrowUpDown,
} from 'lucide-react';
import type { BackendCommitment, AcceptOverrides, DismissPayload, AgendaItem } from '../lib/api';
import { editCommitment, fetchAgenda } from '../lib/api';
import { getPriorityStyle } from '../lib/priorityColor';
import { companyFromEmailOrDomain } from '../lib/org';
import { DismissReasonDialog } from './DismissReasonDialog';
import { ReorderWheel } from './ReorderWheel';
import { OwnershipInfo } from './OwnershipInfo';
import { ownershipOf } from '../lib/ownership';

const TOGI_PURPLE = '#7C5CFC';
const ICON_COL_W = 20;
const ICON_GAP = 10;

/** Compact deal-value formatter: $X / $XK / $X.XM. Mirrors web src/lib/mappers.formatDealValue. */
function formatDealValue(v?: number | null): string | undefined {
  if (v == null || !Number.isFinite(v) || v <= 0) return undefined;
  if (v >= 1_000_000) { const m = v / 1_000_000; return `$${m % 1 === 0 ? m.toFixed(0) : m.toFixed(1)}M`; }
  if (v >= 1_000) return `$${Math.round(v / 1_000)}K`;
  return `$${Math.round(v)}`;
}

function formatDue(iso?: string | null): string | undefined {
  if (!iso) return undefined;
  const d = new Date(iso);
  if (isNaN(d.getTime())) return undefined;
  return d.toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' });
}

/** ISO/datetime → YYYY-MM-DD for <input type="date">. */
function toDateInput(iso?: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  return isNaN(d.getTime()) ? '' : d.toISOString().slice(0, 10);
}

/** Open the Togi web app, optionally deep-linking to a specific task's detail panel. */
function openInApp(taskId?: string | null) {
  try {
    chrome.runtime.sendMessage({ type: 'OPEN_TOGI', task: taskId ?? undefined });
  } catch {
    /* not in an extension context (e.g. unit test) */
  }
}

/** Self-rendered calendar popover. The native <input type="date"> picker does NOT
 *  open inside the InboxSDK sidebar (Shadow DOM), so we render our own. Fixed-positioned
 *  to escape the anchor row's overflow:hidden; anchored to the trigger's screen rect. */
function InlineDatePicker({ value, top, left, onSelect, onClose }: {
  value: string;                       // YYYY-MM-DD or ''
  top: number;
  left: number;
  onSelect: (v: string | null) => void;
  onClose: () => void;
}) {
  const base = value ? new Date(value + 'T00:00:00') : new Date();
  const [view, setView] = useState(new Date(base.getFullYear(), base.getMonth(), 1));
  const y = view.getFullYear();
  const m = view.getMonth();
  const startDow = new Date(y, m, 1).getDay();
  const daysInMonth = new Date(y, m + 1, 0).getDate();
  const today = new Date();
  const fmt = (d: number) => `${y}-${String(m + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
  const todayStr = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
  const cells: (number | null)[] = [];
  for (let i = 0; i < startDow; i++) cells.push(null);
  for (let d = 1; d <= daysInMonth; d++) cells.push(d);
  const W = 226;
  const clampedLeft = Math.max(8, Math.min(left, window.innerWidth - W - 8));
  const navBtn: React.CSSProperties = { background: 'none', border: 'none', cursor: 'pointer', fontSize: 16, color: '#64748B', padding: '0 6px', lineHeight: 1 };
  const footBtn: React.CSSProperties = { background: 'none', border: 'none', cursor: 'pointer', fontSize: 11, fontWeight: 500, color: '#64748B', padding: '2px 4px' };
  // Quick-date presets (mirror the dashboard's DueDatePicker set). onSelect wants YYYY-MM-DD.
  const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const addD = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); return d; };
  const nextMon = () => { const d = new Date(); const delta = ((1 - d.getDay() + 7) % 7) || 7; d.setDate(d.getDate() + delta); return d; };
  const chips: { label: string; get: () => Date }[] = [
    { label: 'Today', get: () => new Date() },
    { label: 'Tmr', get: () => addD(1) },
    { label: 'Next Mon', get: () => nextMon() },
    { label: 'Next Wk', get: () => addD(7) },
  ];
  const chipBtn: React.CSSProperties = { fontSize: 11, padding: '3px 7px', borderRadius: 6, border: '1px solid #e2e8f0', background: 'white', color: '#334155', cursor: 'pointer' };
  return (
    <>
      <div onClick={onClose} style={{ position: 'fixed', inset: 0, zIndex: 2147483646 }} />
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          position: 'fixed', top, left: clampedLeft, zIndex: 2147483647, width: W,
          background: 'white', border: '1px solid #e2e8f0', borderRadius: 10,
          boxShadow: '0 8px 24px rgba(0,0,0,0.14)', padding: 8,
        }}
      >
        <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginBottom: 8 }}>
          {chips.map((c) => (
            <button key={c.label} type="button" onClick={() => { onSelect(ymd(c.get())); onClose(); }} style={chipBtn}>
              {c.label}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
          <button type="button" onClick={() => setView(new Date(y, m - 1, 1))} style={navBtn}>‹</button>
          <span style={{ fontSize: 12, fontWeight: 600, color: '#1E293B' }}>
            {view.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}
          </span>
          <button type="button" onClick={() => setView(new Date(y, m + 1, 1))} style={navBtn}>›</button>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7,1fr)', gap: 2, marginBottom: 2 }}>
          {['S', 'M', 'T', 'W', 'T', 'F', 'S'].map((w, i) => (
            <div key={i} style={{ textAlign: 'center', fontSize: 9, color: '#94A3B8', fontWeight: 600 }}>{w}</div>
          ))}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7,1fr)', gap: 2 }}>
          {cells.map((d, i) => {
            if (d === null) return <div key={i} />;
            const ds = fmt(d);
            const isSel = ds === value;
            return (
              <button
                key={i}
                type="button"
                onClick={() => { onSelect(ds); onClose(); }}
                style={{
                  fontSize: 11, padding: '4px 0', borderRadius: 6, cursor: 'pointer',
                  border: ds === todayStr ? `1px solid ${TOGI_PURPLE}` : '1px solid transparent',
                  background: isSel ? TOGI_PURPLE : 'transparent',
                  color: isSel ? 'white' : '#1E293B', fontWeight: isSel ? 600 : 400,
                }}
              >
                {d}
              </button>
            );
          })}
        </div>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6, borderTop: '1px solid #f1f5f9', paddingTop: 6 }}>
          <button type="button" onClick={() => { onSelect(null); onClose(); }} style={{ ...footBtn, color: '#EF4444' }}>Clear</button>
          <button type="button" onClick={() => { onSelect(todayStr); onClose(); }} style={footBtn}>Today</button>
        </div>
      </div>
    </>
  );
}

interface Props {
  suggestion: BackendCommitment;
  secondary?: boolean;
  onAccept: (overrides?: AcceptOverrides) => Promise<{ taskId: string | null } | void>;
  onDismiss: (payload?: DismissPayload) => Promise<void>;
  // Completion Detection (V1) — when provided, renders a "Done" button
  // and (after click) a "Completed" badge with a 24h Undo affordance.
  // Returns the ISO undoUntil timestamp from the server.
  onComplete?: () => Promise<string | null>;
  // Undo an auto/manual completion. Optional reason ("why undo?") is captured
  // via a skippable dialog and forwarded to POST /reopen.
  onReopen?: (payload?: DismissPayload) => Promise<void>;
  // "Togi should've detected this completed" — opens a Sidebar-level picker to
  // choose the email that completed it, then completes + logs missed-completion
  // feedback. Only wired for open (detected/accepted) cards with a thread.
  onMissedCompletion?: () => void;
  // v2.2: split a composed/manual_merge row back into its constituents.
  onSplit?: () => Promise<void>;
  // v2.2: multi-select mode for merging.
  selectMode?: boolean;
  selected?: boolean;
  onToggleSelect?: () => void;
  // Scroll Gmail thread to source email.
  onJumpToSource?: () => void;
  // Jump to the email that COMPLETED this (closureArtifactId) — completed cards only.
  onJumpToCompletion?: () => void;
}

export function SuggestionCard({
  suggestion, secondary = false,
  onAccept, onDismiss, onComplete, onReopen, onMissedCompletion, onSplit,
  selectMode, selected, onToggleSelect, onJumpToSource, onJumpToCompletion,
}: Props) {
  const [accepting, setAccepting] = useState(false);
  const [dismissing, setDismissing] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [reopening, setReopening] = useState(false);
  const [splitting, setSplitting] = useState(false);
  const [showDismissDialog, setShowDismissDialog] = useState(false);
  const [showUndoDialog, setShowUndoDialog] = useState(false);
  // Reorder wheel (accept-into-agenda-at-#) state.
  const [showWheel, setShowWheel] = useState(false);
  const [wheelLoading, setWheelLoading] = useState(false);
  const [agenda, setAgenda] = useState<AgendaItem[]>([]);
  // Agenda position chosen just now via the wheel — shown immediately (before the
  // backend re-fetch repopulates suggestion.agendaOrder).
  const [acceptedOrder, setAcceptedOrder] = useState<number | null>(null);
  // `done` carries the terminal local states. `completed` was reached either by
  // the user clicking Done OR by an auto-close arriving via Socket.IO. 'accepted'
  // is pre-completion (commitment.status=pending, linked Task exists).
  const initialDone: 'accepted' | 'dismissed' | 'completed' | null =
    suggestion.status === 'completed'
      ? 'completed'
      : suggestion.acceptedAt
        ? 'accepted'
        : null;
  const [done, setDone] = useState<'accepted' | 'dismissed' | 'completed' | null>(initialDone);
  // Task id captured from the accept response — deep-link target for the ↗ arrow.
  const [acceptedTaskId, setAcceptedTaskId] = useState<string | null>(suggestion.taskId ?? null);
  const [undoUntil, setUndoUntil] = useState<string | null>(null);
  const [undoExpired, setUndoExpired] = useState(false);
  const isComposed = suggestion.compositionOrigin === 'composed' || suggestion.compositionOrigin === 'manual_merge';
  // Inline click-to-edit (mirrors the dashboard panel). Saves immediately via PATCH;
  // the backend coalesces rapid edits into ONE feedback row so it isn't spammy.
  const [editingField, setEditingField] = useState<null | 'title' | 'note' | 'link'>(null);
  const [vTitle, setVTitle] = useState(suggestion.title);
  const [vNotes, setVNotes] = useState(suggestion.notes ?? '');
  const [vLink, setVLink] = useState(suggestion.link ?? '');
  const [vDue, setVDue] = useState(toDateInput(suggestion.suggestedDueDate));
  const [vReminder, setVReminder] = useState(toDateInput(suggestion.reminderDate));
  // Custom calendar popover state (native date picker doesn't open in the sidebar).
  const [cal, setCal] = useState<{ field: 'due' | 'reminder'; top: number; left: number } | null>(null);
  const openCal = (field: 'due' | 'reminder', e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    setCal((prev) => (prev?.field === field ? null : { field, top: r.bottom + 6, left: r.left }));
  };
  async function saveField(patch: Parameters<typeof editCommitment>[1]) {
    try { await editCommitment(suggestion.id, patch); } catch (e) { console.error('[togi] inline edit failed', e); }
  }

  const style = getPriorityStyle(suggestion.suggestedPriority ?? 50);
  const badgeColor = style.color;

  // Deal anchor + reasoning derived from real fields.
  const dealValueStr = formatDealValue(suggestion.dealValue);
  // Anchor = "{org the mail is from} – {who it's from}". The org comes from the
  // counterparty's email domain — NOT dealName, which is frequently a person's name
  // (the synthesized deal is named after one contact, or even the user). dealName/
  // sourceSender are last-resort fallbacks only when there's no counterparty at all.
  const anchorContact = (suggestion.counterpartyName ?? '').trim();
  const anchorOrg = companyFromEmailOrDomain(suggestion.counterpartyEmailOrDomain);
  const anchorName =
    [...new Set([anchorOrg, anchorContact].filter(Boolean))].join(' – ')
    || (suggestion.dealName ?? '').trim()
    || suggestion.sourceSender
    || '';

  // The brain-icon "why" is the GENERATED rationale (what's needed / why it matters / why
  // now) — never sourceText, which just echoes the email. Rows detected before v2.8 have no
  // rationale and fall back to the description; hidden when that would only repeat the title.
  const rawReasoning = (suggestion.detectionReasoning || suggestion.description || '').trim();
  const reasoning = rawReasoning === (suggestion.title ?? '').trim() ? '' : rawReasoning;
  const splitIdx = reasoning.search(/\.\s/);
  const firstSentence = splitIdx > 0 ? reasoning.slice(0, splitIdx + 1) : reasoning;
  const restReasoning = splitIdx > 0 ? reasoning.slice(splitIdx + 1) : '';

  async function handleAccept() {
    setAccepting(true);
    try {
      // Plain accept — no agenda position (lands in the dashboard "to order" queue).
      const result = await onAccept({});
      if (result && 'taskId' in result && result.taskId) setAcceptedTaskId(result.taskId);
      setDone('accepted');
    } finally {
      setAccepting(false);
    }
  }

  // Reorder wheel: place this detected commitment into the agenda, then accept
  // it there (accept-at-#). Fetches the current agenda on open.
  async function openReorderWheel() {
    setWheelLoading(true);
    setShowWheel(true);
    try {
      setAgenda(await fetchAgenda());
    } catch {
      setAgenda([]);
    } finally {
      setWheelLoading(false);
    }
  }

  async function handleWheelConfirm(position: number) {
    setAccepting(true);
    try {
      const result = await onAccept({ agendaOrder: position });
      if (result && 'taskId' in result && result.taskId) setAcceptedTaskId(result.taskId);
      setAcceptedOrder(position);
      setShowWheel(false);
      setDone('accepted');
    } finally {
      setAccepting(false);
    }
  }

  // Trash click = skip: Togi did nothing wrong, user just doesn't want it. The
  // backend still records the dismissal but 'no_dev_attention' lands it
  // pre-triaged (devStatus=no_action_needed) so it never becomes a dev ticket.
  // Only the dropdown-arrow feedback form (with a reason/text) creates one.
  const SKIP_PAYLOAD: DismissPayload = { reasonCategory: 'no_dev_attention' };

  async function handleDismissSubmit(payload?: DismissPayload) {
    setShowDismissDialog(false);
    setDismissing(true);
    try {
      const hasFeedback = !!(payload?.reasonCategory || payload?.reasonText);
      await onDismiss(hasFeedback ? payload : SKIP_PAYLOAD);
      setDone('dismissed');
    } finally {
      setDismissing(false);
    }
  }

  async function handleSplit() {
    if (!onSplit || splitting) return;
    setSplitting(true);
    try {
      await onSplit();
    } finally {
      setSplitting(false);
    }
  }

  async function handleComplete() {
    if (!onComplete || completing) return;
    setCompleting(true);
    try {
      const undoUntilIso = await onComplete();
      setUndoUntil(undoUntilIso);
      setUndoExpired(false);
      setDone('completed');
    } finally {
      setCompleting(false);
    }
  }

  async function handleReopen(payload?: DismissPayload) {
    if (!onReopen || reopening) return;
    setReopening(true);
    try {
      await onReopen(payload);
      setShowUndoDialog(false);
      setUndoUntil(null);
      setDone(suggestion.acceptedAt ? 'accepted' : null);
    } finally {
      setReopening(false);
    }
  }

  // Tick the undo deadline forward — when it passes, hide the Undo affordance.
  useEffect(() => {
    if (done !== 'completed' || !undoUntil) return;
    const deadline = new Date(undoUntil).getTime();
    const remaining = deadline - Date.now();
    if (remaining <= 0) {
      setUndoExpired(true);
      return;
    }
    const t = setTimeout(() => setUndoExpired(true), remaining);
    return () => clearTimeout(t);
  }, [done, undoUntil]);

  if (done === 'dismissed') return null;

  // Undo UX: an AUTO-close (Ch2/Ch3) asks "why undo?" and the backend files a dev
  // ticket either way; a manual Done → Undo just reopens (Togi did nothing wrong).
  const isAutoClosed =
    suggestion.closureChannel === 'outbound_match' || suggestion.closureChannel === 'inbound_implicit';

  // ── (ii) COMPLETED — full (non-condensed) card, green accent + "Completed" + Undo ──
  if (done === 'completed') {
    return (
      <div
        style={{
          borderRadius: 12,
          border: '0.5px solid #e8ecf2',
          borderLeft: '3px solid #10B981',
          background: 'white',
          padding: '10px 14px',
          boxShadow: '0 2px 12px rgba(0,0,0,0.05)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, minWidth: 0 }}>
          <span
            style={{
              display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
              width: 18, height: 18, borderRadius: 9999, background: 'rgba(16,185,129,0.12)',
              flexShrink: 0, marginTop: 1,
            }}
          >
            <Check style={{ width: 11, height: 11, color: '#10B981' }} strokeWidth={3} />
          </span>
          <h3
            style={{
              flex: 1, minWidth: 0, margin: 0, fontSize: 14, fontWeight: 500,
              color: '#1E293B', lineHeight: 1.4,
            }}
          >
            {suggestion.title}
          </h3>
        </div>
        {/* Action row — no "Completed" badge (the green tick + being under the
            completed toggle already say it). Icon-only: undo (↺) + jump to the
            email that completed this (↗). Rendered only when there's something to show. */}
        {((onReopen && !undoExpired) || onJumpToCompletion) && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, paddingLeft: 28 }}>
            {onReopen && !undoExpired && (
              <button
                onClick={() => (isAutoClosed ? setShowUndoDialog(true) : handleReopen())}
                disabled={reopening}
                title="Undo completion (24h window)"
                style={{
                  display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'none',
                  border: '1px solid rgba(0,0,0,0.12)', borderRadius: 4, padding: 4,
                  cursor: reopening ? 'not-allowed' : 'pointer', color: '#6B7280',
                  opacity: reopening ? 0.5 : 1, flexShrink: 0,
                }}
              >
                <RotateCcw style={{ width: 12, height: 12 }} />
              </button>
            )}
            {onJumpToCompletion && (
              <button
                onClick={onJumpToCompletion}
                title="View the email that completed this"
                style={{
                  display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'none',
                  border: '1px solid rgba(0,0,0,0.12)', borderRadius: 4, padding: 4,
                  cursor: 'pointer', color: '#6B7280', flexShrink: 0,
                }}
              >
                <ArrowUpRight style={{ width: 12, height: 12 }} />
              </button>
            )}
          </div>
        )}
        {showUndoDialog && (
          <DismissReasonDialog
            variant="undo"
            suggestionTitle={suggestion.title}
            submitLabel="Undo"
            onSubmit={handleReopen}
            onCancel={() => setShowUndoDialog(false)}
          />
        )}
      </div>
    );
  }

  // Accepted commitments render the SAME full card as a detected suggestion (below),
  // differentiated ONLY by: no purple glow ring + no Accept tick (see isAccepted).
  const isAccepted = done === 'accepted';

  // ── DETECTED / ACCEPTED — full card: title + badge, context card, action row ──
  return (
    <>
      {showDismissDialog && (
        <DismissReasonDialog
          suggestionTitle={suggestion.title}
          onSubmit={handleDismissSubmit}
          onCancel={() => setShowDismissDialog(false)}
        />
      )}
      <div
        style={{
          background: 'white',
          border: '0.5px solid #e8ecf2',
          borderRight: `3px solid ${badgeColor}`,
          borderRadius: 12,
          // Suggested (not-yet-accepted) cards get a bright purple glow ring + soft halo so
          // they clearly read as "suggested" vs accepted; accepted cards drop the ring and
          // instead show the "On your Togi dashboard" pin badge inside.
          boxShadow: isAccepted
            ? '0 2px 12px rgba(0,0,0,0.05)'
            : '0 0 0 2px rgba(124,92,252,0.75), 0 0 14px 1px rgba(124,92,252,0.35), 0 2px 12px rgba(0,0,0,0.06)',
          opacity: secondary ? 0.9 : 1,
          transition: 'opacity 0.15s',
        }}
      >
        <div style={{ padding: '14px 16px 12px 16px' }}>
          {/* Accepted commitments show a persistent "on your Togi dashboard" pin badge —
              restored (was dropped when accepted cards were unified with detected ones). */}
          {isAccepted && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 8 }}>
              <Pin style={{ width: 11, height: 11, color: TOGI_PURPLE }} />
              <span style={{ fontSize: 10, fontWeight: 600, color: TOGI_PURPLE, letterSpacing: '0.06em', textTransform: 'uppercase' }}>
                On your Togi dashboard
              </span>
            </div>
          )}
          {/* Header: title + editable score badge */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
            {editingField === 'title' ? (
              <input
                autoFocus
                value={vTitle}
                onChange={(e) => setVTitle(e.target.value)}
                onBlur={() => { setEditingField(null); const t = vTitle.trim(); if (t && t !== suggestion.title) saveField({ title: t }); }}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') (e.currentTarget as HTMLInputElement).blur();
                  if (e.key === 'Escape') { setVTitle(suggestion.title); setEditingField(null); }
                }}
                style={{ flex: 1, minWidth: 0, fontSize: 15, fontWeight: 600, color: '#0F172A', border: `1px solid ${TOGI_PURPLE}`, borderRadius: 6, padding: '3px 7px', outline: 'none' }}
              />
            ) : (
              <h3
                onClick={() => setEditingField('title')}
                title="Click to edit"
                style={{
                  flex: 1, minWidth: 0, margin: 0, fontSize: 15, fontWeight: 600, color: '#0F172A',
                  lineHeight: 1.375, cursor: 'text',
                  display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden',
                }}
              >
                {vTitle}
              </h3>
            )}
            {/* Agenda position — the task's manual # once ordered (via the Reorder
                wheel / dashboard); "N/A" until then (AI scoring is off). */}
            {(() => {
              const order = acceptedOrder ?? suggestion.agendaOrder ?? null;
              const ordered = order != null;
              return (
                <span
                  title={ordered ? `Agenda position #${order}` : 'No agenda position yet — use Reorder to place it'}
                  style={{
                    flexShrink: 0, display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
                    minWidth: 28, height: 22, padding: '0 8px', borderRadius: 11,
                    background: ordered ? 'rgba(124,92,252,0.10)' : '#f1f5f9',
                    border: `1px solid ${ordered ? 'rgba(124,92,252,0.35)' : '#e5e7eb'}`,
                    color: ordered ? TOGI_PURPLE : '#94a3b8', fontSize: 11, fontWeight: 700,
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {ordered ? String(order) : 'N/A'}
                </span>
              );
            })()}
          </div>

          {/* Context card: deal anchor (read-only) + reasoning + editable metadata.
              Mirrors the dashboard detail panel — fields are click-to-edit, saved on blur. */}
          <div style={{ borderRadius: 10, marginTop: 12, backgroundColor: 'rgba(124, 92, 252, 0.04)', padding: '10px 10px 8px 10px' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
              {/* Meta row: source anchor (left) + due / reminder / open-source (right).
                  Always rendered so due + reminder are settable on any card. The date
                  controls are an overlaid transparent <input type="date"> on top of the
                  icon — clicking it opens the native picker (with showPicker() backup). */}
              <div style={{ display: 'flex', alignItems: 'center', overflow: 'hidden', flexWrap: 'nowrap' }}>
                <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', width: ICON_COL_W }}>
                  <LinkIcon size={14} style={{ color: '#94A3B8' }} />
                </div>
                {anchorName && (
                  <span style={{ fontSize: 12, fontWeight: 600, color: '#1E293B', flexShrink: 1, minWidth: 0, marginLeft: 8, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                    {anchorName}
                  </span>
                )}
                {dealValueStr && (
                  <span style={{ fontSize: 11, fontWeight: 500, color: '#64748B', flexShrink: 0, whiteSpace: 'nowrap', marginLeft: 8 }}>
                    {dealValueStr}
                  </span>
                )}
                <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginLeft: 'auto', flexShrink: 0, paddingLeft: 8 }}>
                  {/* Due date */}
                  <button
                    type="button"
                    onClick={(e) => openCal('due', e)}
                    title={vDue ? `Due ${vDue}` : 'Set due date'}
                    style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 4 }}
                  >
                    <Calendar size={14} style={{ color: vDue ? TOGI_PURPLE : '#94A3B8' }} />
                    {vDue && <span style={{ fontSize: 11, fontWeight: 500, color: '#1E293B', whiteSpace: 'nowrap' }}>{formatDue(vDue)}</span>}
                  </button>
                  {/* Reminder (in-app — surfaces in Needs Your Attention when due) */}
                  <button
                    type="button"
                    onClick={(e) => openCal('reminder', e)}
                    title={vReminder ? `Reminder ${vReminder}` : 'Set reminder'}
                    style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', display: 'inline-flex', alignItems: 'center', gap: 4 }}
                  >
                    <Bell size={14} style={{ color: vReminder ? TOGI_PURPLE : '#94A3B8' }} />
                    {vReminder && <span style={{ fontSize: 11, fontWeight: 500, color: '#1E293B', whiteSpace: 'nowrap' }}>{formatDue(vReminder)}</span>}
                  </button>
                  {onJumpToSource && (
                    <button
                      onClick={onJumpToSource}
                      title={[suggestion.sourceSender, suggestion.sourceRef].filter(Boolean).join(' — ') || 'Scroll to source email'}
                      style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#94A3B8', display: 'flex', alignItems: 'center', flexShrink: 0 }}
                    >
                      <Mail size={14} />
                    </button>
                  )}
                </div>
              </div>

              {cal && (
                <InlineDatePicker
                  value={cal.field === 'due' ? vDue : vReminder}
                  top={cal.top}
                  left={cal.left}
                  onSelect={(v) => {
                    if (cal.field === 'due') { setVDue(v ?? ''); saveField({ dueDate: v }); }
                    else { setVReminder(v ?? ''); saveField({ reminderDate: v }); }
                  }}
                  onClose={() => setCal(null)}
                />
              )}

              {reasoning && (
                <div style={{ display: 'flex', alignItems: 'flex-start', gap: ICON_GAP }}>
                  <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', width: ICON_COL_W, marginTop: 2 }}>
                    <Brain size={16} style={{ color: '#8B7AD6', opacity: 0.7 }} />
                  </div>
                  <p style={{ flex: 1, minWidth: 0, margin: 0, fontSize: 12, lineHeight: 1.375, color: 'rgba(107, 90, 207, 0.85)', fontWeight: 400 }}>
                    <span style={{ fontWeight: 600 }}>{firstSentence}</span>{restReasoning}
                  </p>
                </div>
              )}

              {/* Link (editable) */}
              <div style={{ display: 'flex', alignItems: 'center', gap: ICON_GAP }}>
                <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', width: ICON_COL_W }}>
                  <LinkIcon size={14} style={{ color: vLink ? TOGI_PURPLE : '#94A3B8' }} />
                </div>
                {editingField === 'link' ? (
                  <input
                    autoFocus
                    value={vLink}
                    placeholder="https://…"
                    onChange={(e) => setVLink(e.target.value)}
                    onBlur={() => { setEditingField(null); if (vLink.trim() !== (suggestion.link ?? '')) saveField({ link: vLink.trim() }); }}
                    onKeyDown={(e) => { if (e.key === 'Enter') (e.currentTarget as HTMLInputElement).blur(); if (e.key === 'Escape') { setVLink(suggestion.link ?? ''); setEditingField(null); } }}
                    style={{ flex: 1, minWidth: 0, fontSize: 12, color: '#1E293B', border: 'none', background: 'transparent', outline: 'none' }}
                  />
                ) : vLink ? (
                  <a href={vLink} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}
                     style={{ flex: 1, minWidth: 0, fontSize: 12, color: TOGI_PURPLE, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textDecoration: 'none' }}>
                    {vLink}
                  </a>
                ) : (
                  <span onClick={() => setEditingField('link')} style={{ flex: 1, fontSize: 12, fontStyle: 'italic', color: '#94A3B8', cursor: 'text' }}>Add link…</span>
                )}
              </div>

              {/* Note (editable) */}
              <div style={{ display: 'flex', alignItems: 'flex-start', gap: ICON_GAP }}>
                <div style={{ flexShrink: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', width: ICON_COL_W, marginTop: 2 }}>
                  <PenLine size={14} style={{ color: vNotes ? TOGI_PURPLE : '#94A3B8' }} />
                </div>
                {editingField === 'note' ? (
                  <textarea
                    autoFocus
                    value={vNotes}
                    placeholder="Add a note…"
                    rows={2}
                    onChange={(e) => setVNotes(e.target.value)}
                    onBlur={() => { setEditingField(null); if (vNotes !== (suggestion.notes ?? '')) saveField({ notes: vNotes }); }}
                    style={{ flex: 1, minWidth: 0, fontSize: 12, color: '#1E293B', border: 'none', background: 'transparent', outline: 'none', resize: 'vertical', fontFamily: 'inherit' }}
                  />
                ) : (
                  <span onClick={() => setEditingField('note')} style={{ flex: 1, fontSize: 12, color: vNotes ? '#1E293B' : '#94A3B8', fontStyle: vNotes ? 'normal' : 'italic', cursor: 'text', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                    {vNotes || 'Add note…'}
                  </span>
                )}
              </div>

            </div>
          </div>

          {/* Action row */}
          {selectMode ? (
            <label
              title={isComposed ? 'Cannot merge a composed row' : 'Select for merge'}
              style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 10, cursor: isComposed ? 'not-allowed' : 'pointer', opacity: isComposed ? 0.4 : 1 }}
            >
              <input
                type="checkbox"
                checked={!!selected}
                disabled={isComposed}
                onChange={onToggleSelect}
                style={{ width: 16, height: 16, accentColor: TOGI_PURPLE }}
              />
              <span style={{ fontSize: 11, color: '#64748B' }}>Select for merge</span>
            </label>
          ) : (
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 10, marginBottom: 2 }}>
              {/* Accept — hidden once accepted (it already lives on the dashboard) */}
              {!isAccepted && (
              <button
                onClick={handleAccept}
                disabled={accepting || dismissing || completing}
                title="Accept"
                style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: 22, height: 22, borderRadius: '50%', background: 'none', border: 'none', color: '#9CA3AF', cursor: accepting ? 'not-allowed' : 'pointer', opacity: accepting ? 0.5 : 1 }}
                onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#10B981'; }}
                onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
              >
                <Check style={{ width: 14, height: 14 }} strokeWidth={1.5} />
              </button>
              )}
              {/* Dismiss (trash) = skip, no feedback. Arrow beside it = feedback form. */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <button
                  onClick={() => handleDismissSubmit()}
                  disabled={accepting || dismissing}
                  title="Dismiss"
                  style={{ background: 'none', border: 'none', padding: 0, color: '#9CA3AF', cursor: dismissing ? 'not-allowed' : 'pointer', display: 'flex', alignItems: 'center', opacity: dismissing ? 0.5 : 1 }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#EF4444'; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                >
                  <Trash2 style={{ width: 14, height: 14 }} strokeWidth={1.5} />
                </button>
                <button
                  onClick={() => setShowDismissDialog(true)}
                  disabled={accepting || dismissing}
                  title="Dismiss with feedback"
                  style={{ background: 'none', border: 'none', padding: 0, color: '#9CA3AF', cursor: dismissing ? 'not-allowed' : 'pointer', display: 'flex', alignItems: 'center' }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#EF4444'; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                >
                  <ChevronDown style={{ width: 12, height: 12 }} strokeWidth={2} />
                </button>
              </div>
              {/* Secondary actions pushed right */}
              <div style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 6 }}>
                {onMissedCompletion && (
                  <button
                    onClick={onMissedCompletion}
                    title="Already done? Togi missed this — pick the email that completed it"
                    style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center' }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#10B981'; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                  >
                    <CheckCheck style={{ width: 15, height: 15 }} strokeWidth={1.5} />
                  </button>
                )}
                {onComplete && (
                  <button
                    onClick={handleComplete}
                    disabled={completing}
                    title="Mark complete (done)"
                    style={{ background: 'none', border: 'none', padding: 0, cursor: completing ? 'not-allowed' : 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center', opacity: completing ? 0.5 : 1 }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#10B981'; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                  >
                    <CheckCircle2 style={{ width: 15, height: 15 }} strokeWidth={1.5} />
                  </button>
                )}
                {/* ⓘ project + project owner (cached detection tag) */}
                <OwnershipInfo ownership={ownershipOf(suggestion)} />
                <button
                  onClick={() => setEditingField('title')}
                  title="Edit title"
                  style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center' }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#6B7280'; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                >
                  <Pencil style={{ width: 15, height: 15 }} strokeWidth={1.5} />
                </button>
                {onSplit && isComposed && (
                  <button
                    onClick={handleSplit}
                    disabled={splitting || accepting || dismissing}
                    title={`Split into ${suggestion.atomicRecord?.length ?? 'multiple'} commitments`}
                    style={{ background: 'none', border: 'none', padding: 0, cursor: splitting ? 'not-allowed' : 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center', opacity: splitting ? 0.5 : 1 }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#6B7280'; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                  >
                    <Split style={{ width: 15, height: 15 }} strokeWidth={1.5} />
                  </button>
                )}
                {onJumpToSource && (
                  <button
                    onClick={onJumpToSource}
                    title="Scroll to source email"
                    style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center' }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#6B7280'; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                  >
                    <ExternalLink style={{ width: 14, height: 14 }} strokeWidth={1.5} />
                  </button>
                )}
                {isAccepted && (
                  <button
                    onClick={() => openInApp(acceptedTaskId ?? suggestion.taskId)}
                    title="Open in Togi dashboard"
                    style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: '#9CA3AF', display: 'flex', alignItems: 'center' }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = TOGI_PURPLE; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#9CA3AF'; }}
                  >
                    <ArrowUpRight style={{ width: 14, height: 14 }} />
                  </button>
                )}
              </div>
            </div>
          )}

          {/* Reorder — bottom-center: place this commitment into the agenda (accept-at-#) */}
          {!isAccepted && !selectMode && (
            <div style={{ display: 'flex', justifyContent: 'center', marginTop: 8 }}>
              <button
                onClick={openReorderWheel}
                disabled={accepting || wheelLoading}
                title="Reorder — choose where this lands in your agenda"
                style={{
                  display: 'inline-flex', alignItems: 'center', gap: 5,
                  background: 'rgba(124,92,252,0.06)', border: '1px solid rgba(124,92,252,0.25)',
                  borderRadius: 999, padding: '4px 12px',
                  cursor: (accepting || wheelLoading) ? 'not-allowed' : 'pointer',
                  color: TOGI_PURPLE, fontSize: 11, fontWeight: 600,
                }}
              >
                <ArrowUpDown style={{ width: 12, height: 12 }} />
                {wheelLoading ? 'Loading…' : 'Reorder'}
              </button>
            </div>
          )}
          {showWheel && !wheelLoading && (
            <ReorderWheel
              agenda={agenda}
              commitmentTitle={vTitle}
              onConfirm={handleWheelConfirm}
              onCancel={() => setShowWheel(false)}
            />
          )}

          {/* Atomic constituents (composed rows) shown as subtasks — real data only */}
          {isComposed && (suggestion.atomicRecord?.length ?? 0) > 0 && (
            <div style={{ marginTop: 10, paddingTop: 8, borderTop: '0.5px solid #EDF1F6' }}>
              {/* Subtasks always expanded — full text, non-interactive (no collapse). */}
              <div
                style={{
                  display: 'flex', alignItems: 'center', gap: 4, marginBottom: 4,
                  fontSize: 10, fontWeight: 600, color: '#94A3B8', letterSpacing: '0.06em', textTransform: 'uppercase',
                }}
              >
                <ChevronDown style={{ width: 11, height: 11 }} />
                Subtasks ({suggestion.atomicRecord!.length})
              </div>
              {suggestion.atomicRecord!.map((a, i) => {
                // Prefer the clean verb-first title; fall back to description. (|| so an
                // empty-string title falls through to description instead of rendering blank.)
                const label = ((a as Record<string, unknown>).title as string) || ((a as Record<string, unknown>).description as string) || '';
                return (
                  <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, color: '#1E293B', marginTop: i > 0 ? 3 : 0 }}>
                    <span style={{ width: 12, height: 12, borderRadius: '50%', border: '1.5px solid #CBD5E1', flexShrink: 0, marginTop: 2 }} />
                    <span style={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{String(label)}</span>
                  </div>
                );
              })}
            </div>
          )}

          {secondary && (
            <p style={{ fontSize: 11, fontWeight: 500, color: 'rgba(124,92,252,0.8)', margin: '8px 0 0 0' }}>
              Review next →
            </p>
          )}
        </div>
      </div>
    </>
  );
}
