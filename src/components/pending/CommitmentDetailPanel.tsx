import { useState, useEffect, useRef } from 'react';
import { motion } from 'framer-motion';
import { Task } from '@/types/task';
import { EmailPreview } from '@/components/tasks/EmailPreview';
import { TaskCompletionConfirm } from '@/components/tasks/TaskCompletionConfirm';
import {
  FieldRow, InlineEditableText, InlineDate, InlineArea, InlineMinutes, InlineStatus, InlineLink,
} from '@/components/tasks/fields/InlineFields';
import { cn } from '@/lib/utils';
import { format, differenceInCalendarDays } from 'date-fns';
import {
  X, Check, Pause, AlertTriangle, Trash2, Bell,
  Link as LinkIcon, StickyNote, ChevronDown, ChevronRight, Mail, Sparkles, FolderOpen,
} from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar } from '@/components/ui/calendar';
import { TooltipProvider } from '@/components/ui/tooltip';
import { toast } from 'sonner';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { useAwaitingDetail, useSnoozeFollowup, useUnsnoozeFollowup, useUpdateSubAction } from '@/hooks/useApi';
import { CommitmentPanel } from '@/components/commitment/CommitmentPanel';
import { getUiV14Enabled } from '@/components/commitment/v14';

const TOGI = '#7C5CFC';

/**
 * Split a paused task into "{who} · {what}" using the blocker saved at pause time.
 * `what` is intentionally empty (NOT the title) when no blocker text exists, so the
 * UI shows an editable placeholder instead of duplicating the title.
 */
export function counterpartyTitle(task: Task): { who: string; what: string } {
  const who = task.blocker?.personName || 'External party';
  let what = (task.blocker?.text || '').replace(/^waiting on\s+/i, '').trim();
  if (who && what && what.toLowerCase().startsWith(who.toLowerCase())) {
    what = what.slice(who.length).replace(/^[\s·–-]+/, '');
  }
  return { who, what };
}

/** Format a backend ISO timestamp as M/d, falling back to the raw string. */
function fmtIsoDate(iso: string): string {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? iso : format(d, 'M/d');
}

interface CommitmentDetailPanelProps {
  task: Task;
  /** Full task list — used to resolve the parent and child tasks. */
  allTasks: Task[];
  onClose: () => void;
  onUpdate: (task: Task) => void;
  onComplete: (id: string) => void;
  onDelete?: (id: string) => void;
  onEscalate?: (task: Task) => void;
  /** Open another task (parent/child navigation) in the main detail panel. */
  onTaskEdit?: (task: Task) => void;
}

export function CommitmentDetailPanel({
  task, allTasks, onClose, onUpdate, onComplete, onDelete, onEscalate, onTaskEdit,
}: CommitmentDetailPanelProps) {
  const [subtasksOpen, setSubtasksOpen] = useState(false);
  const [expandedFollowUp, setExpandedFollowUp] = useState<number | null>(null);
  const [snoozeOpen, setSnoozeOpen] = useState(false);
  const [pickDateOpen, setPickDateOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [isEditingNote, setIsEditingNote] = useState(false);
  const [noteDraft, setNoteDraft] = useState(task.notes ?? '');
  const [isEditingBlocker, setIsEditingBlocker] = useState(false);
  const [blockerDraft, setBlockerDraft] = useState('');
  const [showEmailThread, setShowEmailThread] = useState(false);
  const emailIconRef = useRef<HTMLButtonElement>(null);

  const { data: detail, isLoading: detailLoading } = useAwaitingDetail(task.id);
  const updateSubAction = useUpdateSubAction();
  // Sub-actions (composed WOO checklist) — optimistic local copy layered over the
  // server value, reset when switching to a different task.
  const [localAtomic, setLocalAtomic] = useState<Array<Record<string, unknown>> | null>(null);
  useEffect(() => { setLocalAtomic(null); }, [task.id]);
  const atomic: Array<Record<string, unknown>> =
    localAtomic ?? (Array.isArray(task.atomicRecord) ? (task.atomicRecord as Array<Record<string, unknown>>) : []);
  const patchSubAction = (i: number, patch: { done?: boolean; title?: string }) => {
    if (!task.commitmentId) return;
    setLocalAtomic(atomic.map((e, idx) => (idx === i ? { ...e, ...patch } : e)));
    updateSubAction.mutate(
      { commitmentId: task.commitmentId, index: i, patch },
      { onSuccess: (updated) => setLocalAtomic(updated) },
    );
  };
  const snoozeFollowup = useSnoozeFollowup();
  const unsnoozeFollowup = useUnsnoozeFollowup();

  const snoozedUntilIso = detail?.followUpSnoozedUntil ?? null;

  /** Snooze the follow-up nudge until `date` (default 9am that day). */
  function snoozeFollowupUntil(date: Date, mode: 'date' | 'until_reply' = 'date', label?: string) {
    if (!task.commitmentId) { toast.error('No linked commitment to snooze'); return; }
    const until = new Date(date);
    until.setHours(9, 0, 0, 0);
    snoozeFollowup.mutate(
      { commitmentId: task.commitmentId, taskId: task.id, until: until.toISOString(), mode },
      { onSuccess: () => toast.success(label ?? `Follow-up snoozed until ${format(until, 'MMM d')}`) },
    );
    setPickDateOpen(false);
    setSnoozeOpen(false);
  }

  function snoozeFollowupInDays(days: number, mode: 'date' | 'until_reply' = 'date', label?: string) {
    const d = new Date();
    d.setDate(d.getDate() + days);
    snoozeFollowupUntil(d, mode, label);
  }

  function unsnoozeFollowupNow() {
    if (!task.commitmentId) return;
    unsnoozeFollowup.mutate(
      { commitmentId: task.commitmentId, taskId: task.id },
      { onSuccess: () => toast.success('Follow-up resumed') },
    );
  }

  // Reset transient UI on task swap
  useEffect(() => {
    setExpandedFollowUp(null);
    setSubtasksOpen(false);
    setIsEditingNote(false);
    setNoteDraft(task.notes ?? '');
    setIsEditingBlocker(false);
    setShowEmailThread(false);
  }, [task.id, task.notes]);

  // Esc to close
  useEffect(() => {
    if (getUiV14Enabled()) return; // the v14 panel owns Esc
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);

  const { who, what } = counterpartyTitle(task);
  // Togi insight = genuine context reasoning only. Do NOT fall back to the
  // description here — it's shown in DETAILS, and echoing it duplicated the card.
  const reasoning = (task.contextReasoning ?? '').trim();
  // Context-card source line = the email subject, but only when it says something
  // beyond the panel title right above it (else it just repeated the title).
  const sourceLabel = (task.sourceSubject ?? task.sourceRef ?? '').trim();
  const showSourceLabel = !!sourceLabel && sourceLabel !== (task.title ?? '').trim();

  // Single dueDate model: overdue → "Xd LATE (M/d)" in red; future → quiet date.
  const lateDays = task.dueDate ? -differenceInCalendarDays(task.dueDate, new Date()) : 0;
  const isLate = !!task.dueDate && lateDays > 0;

  const parentTask = task.parentId ? allTasks.find((t) => t.id === task.parentId) : undefined;
  const childTasks = allTasks
    .filter((t) => t.parentId === task.id)
    .sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0));

  const saveNote = () => {
    setIsEditingNote(false);
    const trimmed = noteDraft.trim();
    if ((task.notes ?? '') !== trimmed) {
      onUpdate({ ...task, notes: trimmed || undefined });
    }
  };

  // Project (parent) due date — distinct from this commitment's own due date.
  const projectDueDate = parentTask?.dueDate;

  // Editable "who · what" — persists to task.blocker (same shape the "waiting on" prompt writes).
  const startEditBlocker = () => {
    const prefill = task.blocker
      ? [task.blocker.personName, task.blocker.text].filter(Boolean).join(' — ')
      : '';
    setBlockerDraft(prefill);
    setIsEditingBlocker(true);
  };

  const saveBlocker = () => {
    setIsEditingBlocker(false);
    const raw = blockerDraft.trim();
    if (!raw) return;
    const parts = raw.split(/\s*[—–-]\s*/);
    const newWho = parts.length > 1 ? parts[0].trim() : '';
    const newWhat = parts.length > 1 ? parts.slice(1).join(' — ').trim() : raw;
    const initials = newWho
      ? newWho.split(/\s+/).map((w) => w[0]).join('').toUpperCase().slice(0, 2)
      : undefined;
    onUpdate({
      ...task,
      blocker: {
        text: newWhat || raw,
        personName: newWho || task.blocker?.personName,
        personInitials: initials || task.blocker?.personInitials,
        setAt: task.blocker?.setAt ?? new Date(),
      },
    });
  };

  const history = detail?.history ?? [];
  const followUps = detail?.followUps ?? [];

  // Rollout 06: the v14 panel (localStorage `togi_ui_v14`). Snooze lives in its Nudge cell.
  if (getUiV14Enabled()) {
    return (
      <CommitmentPanel
        task={task}
        allTasks={allTasks}
        onClose={onClose}
        onUpdate={onUpdate}
        onComplete={onComplete}
        onDelete={onDelete}
        onOpenTask={onTaskEdit}
        onEscalate={onEscalate}
      />
    );
  }

  return (
    <TooltipProvider delayDuration={200}>
      <motion.div
        initial={{ width: 0, opacity: 0 }}
        animate={{ width: 360, opacity: 1 }}
        exit={{ width: 0, opacity: 0 }}
        transition={{ duration: 0.3, ease: [0.25, 1, 0.5, 1] }}
        className="border-l border-border bg-card flex flex-col h-full shrink-0 overflow-hidden"
      >
        {/* ===== HEADER (pinned) ===== */}
        <div style={{ padding: '14px 12px 12px 12px', borderBottom: '1px solid #E8ECF2' }}>
          <div className="flex items-center gap-3">
            <div className="flex-1 min-w-0">
              <InlineEditableText
                value={task.title}
                placeholder="Untitled commitment"
                onSave={(v) => { if (v) onUpdate({ ...task, title: v }); }}
                textClassName="text-[16px] font-semibold leading-snug"
              />
            </div>
            <button
              onClick={onClose}
              className="shrink-0 w-7 h-7 flex items-center justify-center rounded hover:bg-muted text-muted-foreground"
              aria-label="Close panel"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* ===== SCROLLABLE BODY ===== */}
        <div className="flex-1 overflow-y-auto pb-4" style={{ paddingLeft: 12, paddingRight: 12 }}>
          {/* Pending completion-confirm (Ch2/Ch3) attached to this commitment — not standalone. */}
          <div className="mt-3 empty:hidden"><TaskCompletionConfirm commitmentId={task.commitmentId} /></div>
          {/* Source / context card */}
          <div
            className="rounded-[10px]"
            style={{ backgroundColor: 'rgba(124, 92, 252, 0.04)', padding: '10px', marginTop: 12 }}
          >
            <div className="flex items-center gap-2 flex-wrap">
              <LinkIcon size={14} style={{ color: 'hsl(var(--muted-foreground))' }} className="shrink-0" />
              {showSourceLabel && (
                <span className="text-[12px] font-semibold text-foreground truncate">
                  {sourceLabel}
                </span>
              )}
              {task.dealValue && (
                <span className="text-[11px] font-medium text-muted-foreground">
                  {task.dealValue}
                </span>
              )}
              {projectDueDate && (
                <span
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-muted-foreground"
                  title="Project due date (parent)"
                >
                  <FolderOpen size={12} className="text-muted-foreground/60" />
                  Project {format(projectDueDate, 'M/d')}
                </span>
              )}
              <div className="ml-auto flex items-center gap-2 text-muted-foreground/60">
                {task.source === 'email' && task.sourceThreadId ? (
                  <button
                    ref={emailIconRef}
                    onClick={() => setShowEmailThread((v) => !v)}
                    title="Preview email thread"
                    className="hover:text-foreground transition-colors"
                  >
                    <Mail size={13} />
                  </button>
                ) : (
                  <Mail size={13} />
                )}
              </div>
            </div>

            {/* Togi insight callout — only when there's real context reasoning that
                isn't just the Description repeated (which lives in DETAILS below). */}
            {reasoning && reasoning !== (task.description ?? '').trim() && (
              <div className="flex items-start gap-2 mt-2.5 pt-2.5 border-t border-[#7C5CFC]/10">
                <Sparkles size={13} style={{ color: TOGI }} className="shrink-0 mt-0.5" />
                <p className="text-[12px] leading-snug">
                  <span className="font-semibold text-foreground">{reasoning}</span>
                </p>
              </div>
            )}
          </div>

          {/* Add note row — inline editable, persists via onUpdate */}
          <div className="mt-3">
            {isEditingNote ? (
              <textarea
                autoFocus
                value={noteDraft}
                onChange={(e) => setNoteDraft(e.target.value)}
                onBlur={saveNote}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) saveNote();
                  if (e.key === 'Escape') { setNoteDraft(task.notes ?? ''); setIsEditingNote(false); }
                }}
                rows={3}
                placeholder="Add note…"
                className="w-full text-[12px] leading-relaxed bg-muted/30 rounded-md p-2 outline-none border border-border focus:border-togi-violet/50 resize-none"
              />
            ) : task.notes ? (
              <p
                onClick={() => setIsEditingNote(true)}
                className="text-[12px] text-foreground leading-relaxed whitespace-pre-wrap cursor-text hover:bg-muted/20 rounded px-1 -mx-1"
              >
                {task.notes}
              </p>
            ) : (
              <button
                onClick={() => setIsEditingNote(true)}
                className="inline-flex items-center gap-1.5 text-[12px] text-muted-foreground/60 italic hover:text-foreground transition-colors"
              >
                <StickyNote className="w-3 h-3" />
                Add note…
              </button>
            )}
          </div>

          {/* Metadata row: Est. lateness · due date · link */}
          <div className="flex items-center flex-wrap gap-x-1.5 gap-y-1 mt-3 text-[12px] text-muted-foreground">
            <Popover>
              <PopoverTrigger asChild>
                <button
                  className={cn(
                    'tabular-nums hover:underline decoration-dotted underline-offset-2',
                    isLate ? 'text-red-700 font-semibold' : task.dueDate ? 'text-muted-foreground' : 'italic text-muted-foreground/60'
                  )}
                >
                  {isLate
                    ? `Commitment ${lateDays}d LATE (${format(task.dueDate!, 'M/d')})`
                    : task.dueDate
                      ? `Commitment due ${format(task.dueDate, 'M/d')}`
                      : 'Set commitment due date'}
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="start">
                <Calendar
                  mode="single"
                  selected={task.dueDate}
                  onSelect={(d) => d && onUpdate({ ...task, dueDate: d })}
                  initialFocus
                  className={cn('p-3 pointer-events-auto')}
                />
              </PopoverContent>
            </Popover>
          </div>

          {/* Counterparty action line — editable: "{who} — {what}", persisted to task.blocker */}
          <div className="mt-2 text-[12px]">
            {isEditingBlocker ? (
              <input
                autoFocus
                value={blockerDraft}
                onChange={(e) => setBlockerDraft(e.target.value)}
                onBlur={saveBlocker}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') saveBlocker();
                  if (e.key === 'Escape') setIsEditingBlocker(false);
                }}
                placeholder="e.g., James Chen — API integration review"
                className="w-full text-[12px] bg-muted/30 rounded-md px-2 py-1 outline-none border border-border focus:border-togi-violet/50"
              />
            ) : (
              <button
                onClick={startEditBlocker}
                className="w-full text-left text-muted-foreground hover:bg-muted/20 rounded px-1 -mx-1 transition-colors"
                title="Edit what and who you're waiting on"
              >
                <span className="font-medium text-foreground/80">{who}</span>
                <span className="mx-1.5 text-muted-foreground/50">·</span>
                {what ? what : <span className="italic text-muted-foreground/50">Add what you're waiting on</span>}
              </button>
            )}
          </div>

          {/* DETAILS — editable metadata, consistent with the dashboard sidebar */}
          <section className="mt-4 pt-3 border-t border-border/50">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-1.5">
              Details
            </div>
            <FieldRow label="Description">
              <InlineEditableText
                value={task.description}
                placeholder="Add a description…"
                multiline
                onSave={(v) => onUpdate({ ...task, description: v })}
              />
            </FieldRow>
            <FieldRow label="Reminder">
              <InlineDate value={task.reminderDate} placeholder="Set reminder" icon={Bell} onChange={(d) => onUpdate({ ...task, reminderDate: d })} />
            </FieldRow>
            <FieldRow label="Link">
              <InlineLink url={task.link} label={task.linkLabel} onSave={(url, label) => onUpdate({ ...task, link: url, linkLabel: label })} />
            </FieldRow>
            <FieldRow label="Area">
              <InlineArea value={task.area} onChange={(a) => onUpdate({ ...task, area: a })} />
            </FieldRow>
            <FieldRow label="Estimate">
              <InlineMinutes value={task.estimatedMinutes} onChange={(m) => onUpdate({ ...task, estimatedMinutes: m })} />
            </FieldRow>
            <FieldRow label="Status">
              <InlineStatus value={task.status} onChange={(s) => onUpdate({ ...task, status: s })} />
            </FieldRow>
          </section>

          {/* SUB-ACTIONS — composed/merged constituents. Each is a check-off item:
              toggle done (strikethrough; does NOT close the parent WOO) + edit its label. */}
          {atomic.length > 0 && (
            <section className="mt-5">
              <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-2">
                Sub-actions ({atomic.length})
              </div>
              <ul className="space-y-1.5">
                {atomic.map((rec, i) => {
                  const label = (rec.title as string) || (rec.description as string) || '';
                  if (!label) return null;
                  const done = !!rec.done;
                  return (
                    <li key={i} className="flex items-start gap-2 text-[12px]">
                      <button
                        type="button"
                        onClick={() => patchSubAction(i, { done: !done })}
                        title={done ? 'Mark not done' : 'Mark done'}
                        className="mt-0.5 shrink-0"
                      >
                        {done ? (
                          <span className="inline-flex items-center justify-center w-3.5 h-3.5 rounded-full bg-emerald-500/15">
                            <Check className="w-2.5 h-2.5 text-emerald-600" strokeWidth={3} />
                          </span>
                        ) : (
                          <span className="block w-3.5 h-3.5 rounded-full border-[1.5px] border-muted-foreground/40 hover:border-emerald-500/60 transition-colors" />
                        )}
                      </button>
                      <div className="flex-1 min-w-0 break-words">
                        <InlineEditableText
                          value={label}
                          placeholder="Sub-action"
                          onSave={(v) => { if (v) patchSubAction(i, { title: v }); }}
                          textClassName={cn('text-[12px]', done && 'line-through')}
                        />
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {/* PROJECT HISTORY */}
          <section className="mt-5">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-2">
              Project history
            </div>
            {detailLoading ? (
              <p className="text-[11px] text-muted-foreground/60">Loading history…</p>
            ) : history.length === 0 ? (
              <p className="text-[11px] text-muted-foreground/60">No history yet.</p>
            ) : (
              <ol className="relative border-l border-border/60 ml-1 space-y-2">
                {history.map((ev, i) => (
                  <li key={i} className="pl-3 relative">
                    <span className="absolute -left-[3px] top-[6px] w-1.5 h-1.5 rounded-full bg-muted-foreground/40" />
                    <span className="text-[11px] text-muted-foreground text-left block">
                      <span className="tabular-nums font-medium text-foreground/70">{fmtIsoDate(ev.date)}:</span>{' '}
                      {ev.text}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </section>

          {/* FOLLOW-UPS */}
          <section className="mt-5">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-2">
              Follow-ups
            </div>
            {detailLoading ? (
              <p className="text-[11px] text-muted-foreground/60">Loading follow-ups…</p>
            ) : followUps.length > 0 ? (
              <ul className="space-y-1.5">
                {followUps.map((fu, i) => {
                  const open = expandedFollowUp === i;
                  return (
                    <li key={i} className="rounded-md border border-border/60 bg-card overflow-hidden">
                      <button
                        onClick={() => setExpandedFollowUp(open ? null : i)}
                        className="w-full flex items-center gap-2 px-2 py-1.5 text-left hover:bg-muted/30"
                      >
                        <Mail className="w-3 h-3 text-muted-foreground/60" />
                        <span className="tabular-nums text-[11px] text-muted-foreground">{fmtIsoDate(fu.date)}</span>
                        <span className={cn(
                          'text-[10px] uppercase tracking-wide px-1.5 py-0.5 rounded',
                          fu.status === 'sent' && 'bg-muted text-muted-foreground',
                          fu.status === 'drafted' && 'bg-amber-500/10 text-amber-600',
                        )}>{fu.status}</span>
                        <span className="ml-auto">
                          {open ? <ChevronDown className="w-3 h-3 text-muted-foreground" /> : <ChevronRight className="w-3 h-3 text-muted-foreground" />}
                        </span>
                      </button>
                      {open && (
                        <div className="px-2 pb-2 text-[12px] text-foreground whitespace-pre-wrap leading-relaxed">
                          {fu.subject && <p className="font-medium mb-1">{fu.subject}</p>}
                          {fu.body || <span className="text-muted-foreground/60 italic">No content.</span>}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="text-[11px] text-muted-foreground/60">No follow-ups yet.</p>
            )}
          </section>

          {/* ESCALATIONS — section stays visible; data intentionally empty until the feature ships */}
          <section className="mt-5">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-2">
              Escalations
            </div>
          </section>

          {/* PARENT / SUBTASKS — wired to real task hierarchy */}
          <section className="mt-5">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-1.5">
              Parent
            </div>
            {parentTask ? (
              <button
                onClick={() => onTaskEdit?.(parentTask)}
                className="text-[12px] text-foreground hover:text-togi-violet hover:underline text-left transition-colors"
              >
                {parentTask.title}
              </button>
            ) : (
              <p className="text-[12px] text-muted-foreground">No parent</p>
            )}

            <button
              onClick={() => setSubtasksOpen((v) => !v)}
              className="mt-3 flex items-center gap-1 text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 hover:text-foreground"
            >
              {subtasksOpen ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
              Subtasks {childTasks.length > 0 && `(${childTasks.length})`}
            </button>
            {subtasksOpen && (
              <div className="mt-2 pl-4 space-y-1.5">
                {childTasks.length === 0 ? (
                  <p className="text-[12px] text-muted-foreground/60">No subtasks yet.</p>
                ) : (
                  childTasks.map((s) => {
                    const done = s.status === 'completed';
                    return (
                      <button
                        key={s.id}
                        onClick={() => onTaskEdit?.(s)}
                        className="flex items-center gap-2 text-[12px] text-left hover:text-togi-violet transition-colors"
                      >
                        <span className={cn('w-1.5 h-1.5 rounded-full shrink-0',
                          done ? 'bg-emerald-500' : 'bg-muted-foreground/30')} />
                        <span className={cn(done && 'line-through text-muted-foreground')}>{s.title}</span>
                      </button>
                    );
                  })
                )}
              </div>
            )}
          </section>
        </div>

        {/* Snoozed banner — follow-up nudge muted until a date (auto-wakes on reply). */}
        {snoozedUntilIso && (
          <div className="mx-3 mb-2 flex items-center gap-2 rounded-md bg-muted/60 px-3 py-2 text-[12px] text-muted-foreground">
            <Pause className="w-3.5 h-3.5 shrink-0" />
            <span className="flex-1">
              Follow-up snoozed until{' '}
              <span className="font-medium text-foreground">{fmtIsoDate(snoozedUntilIso)}</span>
            </span>
            <button
              className="font-medium text-[12px] hover:underline"
              style={{ color: TOGI }}
              onClick={unsnoozeFollowupNow}
            >
              Unsnooze
            </button>
          </div>
        )}

        {/* Footer action row */}
        <div className="border-t border-border px-2 py-2 flex items-center gap-1">
          <FooterAction
            icon={<Check className="w-3.5 h-3.5" />}
            label="Complete"
            onClick={() => { onComplete(task.id); toast.success('Marked complete'); onClose(); }}
          />
          <Popover open={snoozeOpen} onOpenChange={setSnoozeOpen}>
            <PopoverTrigger asChild>
              <button className="flex items-center gap-1 px-2 py-1.5 rounded text-[12px] text-muted-foreground hover:bg-muted hover:text-foreground transition-colors">
                <Pause className="w-3.5 h-3.5" />
                Snooze
              </button>
            </PopoverTrigger>
            <PopoverContent className="w-52 p-1" align="start">
              {([
                { label: 'Tomorrow', days: 1 },
                { label: 'In 3 days', days: 3 },
                { label: 'In 1 week', days: 7 },
                { label: 'In 2 weeks', days: 14 },
              ] as const).map((o) => (
                <button
                  key={o.label}
                  className="w-full text-left px-2 py-1.5 text-[12px] rounded hover:bg-muted"
                  onClick={() => snoozeFollowupInDays(o.days)}
                >
                  {o.label}
                </button>
              ))}
              <button
                className="w-full text-left px-2 py-1.5 text-[12px] rounded hover:bg-muted"
                onClick={() => snoozeFollowupInDays(30, 'until_reply', 'Snoozed until they reply')}
              >
                Until they reply
              </button>
              <div className="my-1 border-t border-border" />
              <Popover open={pickDateOpen} onOpenChange={setPickDateOpen}>
                <PopoverTrigger asChild>
                  <button className="w-full text-left px-2 py-1.5 text-[12px] rounded hover:bg-muted">
                    Pick a date…
                  </button>
                </PopoverTrigger>
                <PopoverContent className="w-auto p-0" align="start" side="right">
                  <Calendar
                    mode="single"
                    disabled={(d) => d < new Date(new Date().setHours(0, 0, 0, 0))}
                    onSelect={(d) => { if (d) snoozeFollowupUntil(d); }}
                  />
                </PopoverContent>
              </Popover>
            </PopoverContent>
          </Popover>
          <FooterAction
            icon={<AlertTriangle className="w-3.5 h-3.5" />}
            label="Escalate"
            onClick={() => onEscalate?.(task)}
          />
          <div className="ml-auto" />
          <FooterAction
            icon={<Trash2 className="w-3.5 h-3.5" />}
            label=""
            onClick={() => setConfirmDelete(true)}
            tone="danger"
          />
        </div>

        <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
          <DialogContent className="max-w-sm">
            <DialogHeader>
              <DialogTitle>Delete this commitment?</DialogTitle>
              <DialogDescription>This action can't be undone.</DialogDescription>
            </DialogHeader>
            <div className="flex justify-end gap-2 mt-3">
              <button
                onClick={() => setConfirmDelete(false)}
                className="px-3 py-1.5 rounded text-[12px] text-muted-foreground hover:bg-muted"
              >
                Cancel
              </button>
              <button
                onClick={() => {
                  onDelete?.(task.id);
                  setConfirmDelete(false);
                  onClose();
                }}
                className="px-3 py-1.5 rounded text-[12px] font-medium text-white bg-red-500 hover:bg-red-600"
              >
                Delete
              </button>
            </div>
          </DialogContent>
        </Dialog>

        {task.source === 'email' && task.sourceThreadId && (
          <EmailPreview
            threadId={task.sourceThreadId}
            sourceRef={task.sourceSubject ?? task.sourceRef}
            anchorRef={emailIconRef as React.RefObject<HTMLElement>}
            open={showEmailThread}
            onClose={() => setShowEmailThread(false)}
          />
        )}
      </motion.div>
    </TooltipProvider>
  );
}

function FooterAction({
  icon, label, onClick, tone = 'default',
}: { icon: React.ReactNode; label: string; onClick?: () => void; tone?: 'default' | 'danger' }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'flex items-center gap-1 px-2 py-1.5 rounded text-[12px] transition-colors',
        tone === 'danger'
          ? 'text-muted-foreground hover:bg-red-500/10 hover:text-red-600'
          : 'text-muted-foreground hover:bg-muted hover:text-foreground',
      )}
    >
      {icon}
      {label && <span>{label}</span>}
    </button>
  );
}
