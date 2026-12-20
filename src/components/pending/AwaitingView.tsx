import { useMemo, useState, useEffect, useRef } from 'react';
import { Task } from '@/types/task';
import { cn } from '@/lib/utils';
import { EmailPreview } from '@/components/tasks/EmailPreview';
import {
  ArrowLeft, Filter, Clock, Mail, Video, Pencil, Calendar as CalIcon,
  GripVertical, Play, Paperclip, ArrowUpRight,
} from 'lucide-react';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar } from '@/components/ui/calendar';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { format, addDays, nextMonday } from 'date-fns';
import { CommitmentDetailPanel, counterpartyTitle } from './CommitmentDetailPanel';
import { AnimatePresence } from 'framer-motion';
import { useMergeWaitingOn } from '@/hooks/useApi';
import { getPillState, lateDays } from '@/lib/awaiting';

const TOGI = '#7C5CFC';
const AMBER = '#D97706';

function getAwaitingParty(task: Task): 'internal' | 'external' {
  if (task.awaitingParty) return task.awaitingParty;
  const text = `${task.blocker?.personName ?? ''} ${task.blocker?.text ?? ''}`.toLowerCase();
  if (/team|finance|legal|vp|manager|approval|sign-off|internal/i.test(text)) return 'internal';
  return 'external';
}

function parseDealK(t: Task): number | null {
  if (!t.dealValue) return null;
  const m = t.dealValue.match(/\$?([\d.]+)\s*([KMkm]?)/);
  if (!m) return null;
  const n = parseFloat(m[1]);
  return m[2].toUpperCase() === 'M' ? n * 1000 : n;
}


/** The date used for sorting/display: explicit deadline, else the soft estimated date. */
function effectiveDue(task: Task): Date | undefined {
  return task.dueDate ?? task.inferredDueDate;
}

// ── Editable due-date cell (right-side calendar chip) ───────────────────────
// Click the shown date — explicit OR the soft inferred estimate — to open a
// calendar and set/adjust the real dueDate. Picking a date makes it explicit
// (no longer italic/estimated); Clear reverts to the estimate. Persists via
// onChange -> onTaskUpdate -> PATCH /api/tasks/{id}.
function DueDateCell({
  task, due, inferred, late, onChange,
}: {
  task: Task;
  due: Date | undefined;
  inferred: boolean;
  late: number | null;
  onChange: (d?: Date) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          onClick={(e) => e.stopPropagation()}
          className="inline-flex items-center gap-1 rounded px-1 -mx-1 hover:bg-muted/50 transition-colors"
          title={inferred ? 'Estimated date — click to set a due date' : 'Click to change the due date'}
        >
          <CalIcon className={cn('w-3.5 h-3.5', inferred ? 'text-muted-foreground/30' : 'text-muted-foreground/50')} />
          {due ? (
            <span className={cn(
              'text-[11px] whitespace-nowrap',
              late !== null
                ? 'text-red-600 font-semibold'
                : inferred
                  ? 'text-muted-foreground/50 italic border-b border-dotted border-muted-foreground/40'
                  : 'text-muted-foreground',
            )}>
              {format(due, 'M/d')}
            </span>
          ) : (
            <span className="text-[11px] text-muted-foreground/40 italic">Set date</span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="end" onClick={(e) => e.stopPropagation()}>
        <div className="flex gap-1 flex-wrap p-2 pb-1">
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(new Date()); setOpen(false); }}>Today</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(addDays(new Date(), 1)); setOpen(false); }}>Tomorrow</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(nextMonday(new Date())); setOpen(false); }}>Next Mon</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(addDays(new Date(), 7)); setOpen(false); }}>Next week</Button>
        </div>
        <Calendar
          mode="single"
          selected={due ?? undefined}
          onSelect={(d) => { if (d) { onChange(d); setOpen(false); } }}
          initialFocus
          className="p-3 pointer-events-auto"
        />
        {task.dueDate && (
          <button
            onClick={() => { onChange(undefined); setOpen(false); }}
            className="w-full text-[11px] text-muted-foreground hover:text-foreground py-1.5 border-t border-border"
          >
            {task.inferredDueDate ? 'Clear — revert to estimate' : 'Clear date'}
          </button>
        )}
      </PopoverContent>
    </Popover>
  );
}

// ── Right-aligned action button (Send / Follow up / Escalate) ───────────────
// Backend wiring lands later — clicks are intentionally no-op toasts for now.
function RowActionButton({
  task, onSend, onReview, onCompose, onEscalate,
}: {
  task: Task;
  onSend: () => void;
  onReview: () => void;
  onCompose: () => void;
  onEscalate: () => void;
}) {
  const state = getPillState(task);

  // Escalate: amber ghost
  if (state === 'escalate') {
    return (
      <button
        onClick={(e) => { e.stopPropagation(); onEscalate(); }}
        className="inline-flex items-center justify-center h-7 px-2.5 rounded text-[11px] font-medium border transition-colors hover:bg-amber-500/10 whitespace-nowrap"
        style={{ borderColor: AMBER, color: AMBER }}
      >
        Escalate →
      </button>
    );
  }

  // Draft ready: filled purple Send + hover "Review first"
  if (state === 'reviewDraft') {
    return (
      <span className="inline-flex items-center gap-1.5 group/act">
        <button
          onClick={(e) => { e.stopPropagation(); onReview(); }}
          className="hidden group-hover/act:inline text-[11px] text-muted-foreground hover:text-foreground hover:underline whitespace-nowrap"
        >
          Review first
        </button>
        <button
          onClick={(e) => { e.stopPropagation(); onSend(); }}
          className="inline-flex items-center justify-center h-7 px-2.5 rounded text-[11px] font-semibold text-white hover:opacity-90 transition-opacity whitespace-nowrap"
          style={{ background: TOGI }}
        >
          Send →
        </button>
      </span>
    );
  }

  // Default: ghost outline "Follow up →"
  return (
    <button
      onClick={(e) => { e.stopPropagation(); onCompose(); }}
      className="inline-flex items-center justify-center h-7 px-2.5 rounded text-[11px] font-medium border border-border text-muted-foreground hover:text-foreground hover:bg-foreground/[0.03] transition-colors whitespace-nowrap"
    >
      Follow up →
    </button>
  );
}

// ── Filter chip ─────────────────────────────────────────────────────────────
function FilterChip({
  active, onClick, children,
}: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'px-1.5 py-0.5 rounded transition-colors text-[12px]',
        active
          ? 'text-foreground font-medium'
          : 'text-muted-foreground/70 hover:text-foreground',
      )}
    >
      {children}
    </button>
  );
}

// ── Source icon — Mail toggles the EmailPreview popover (matches main dashboard) ─
function SourceThreadIcon({ task }: { task: Task }) {
  const [showEmailThread, setShowEmailThread] = useState(false);
  const emailIconRef = useRef<HTMLButtonElement>(null);

  if (task.source === 'meeting') return <Video className="w-3.5 h-3.5 text-muted-foreground/60" />;
  if (task.source === 'manual') return <Pencil className="w-3.5 h-3.5 text-muted-foreground/60" />;

  // email (and unknown source) — clickable when we have a thread to preview
  const clickable = !!(task.sourceThreadId || task.sourceRef);
  return (
    <>
      <button
        ref={emailIconRef}
        onClick={(e) => {
          e.stopPropagation();
          if (task.sourceThreadId) setShowEmailThread((v) => !v);
          else if (task.sourceRef) toast(`Source: ${task.sourceRef}`);
        }}
        className="p-0"
        style={{ cursor: clickable ? 'pointer' : 'default' }}
        title={task.sourceThreadId ? 'Preview email thread' : undefined}
      >
        <Mail className="w-3.5 h-3.5 text-muted-foreground/60 hover:text-foreground transition-colors" />
      </button>
      {task.sourceThreadId && (
        <EmailPreview
          threadId={task.sourceThreadId}
          sourceRef={task.sourceSubject ?? task.sourceRef}
          anchorRef={emailIconRef as React.RefObject<HTMLElement>}
          open={showEmailThread}
          onClose={() => setShowEmailThread(false)}
        />
      )}
    </>
  );
}

// ── Main view ───────────────────────────────────────────────────────────────
interface AwaitingViewProps {
  tasks: Task[];
  onBackToFocus?: () => void;
  onReactivatePending?: (task: Task) => void;
  onTaskUpdate?: (task: Task) => void;
  onTaskComplete?: (id: string) => void;
  onTaskEdit?: (task: Task) => void;
  onTaskDelete?: (id: string) => void;
  /** Preset filter applied when opened from the stats strip ("to nudge" / "late"). */
  initialFilter?: 'all' | 'nudge' | 'late';
  /** Task id to auto-open in the detail panel (deep-link from the extension). */
  initialOpenAwaitingId?: string | null;
}

export function AwaitingView({
  tasks, onBackToFocus, onReactivatePending, onTaskUpdate, onTaskComplete, onTaskEdit, onTaskDelete,
  initialFilter, initialOpenAwaitingId,
}: AwaitingViewProps) {
  const [followUpOnly, setFollowUpOnly] = useState(false);
  const [lateOnly, setLateOnly] = useState(false);
  const [audienceFilter, setAudienceFilter] = useState<'all' | 'internal' | 'external'>('all');
  const [dealFilter, setDealFilter] = useState<'all' | '500plus' | '100to500' | 'under100'>('all');
  const [sortBy, setSortBy] = useState<'oldest' | 'due'>('oldest');
  const [escalationFor, setEscalationFor] = useState<Task | null>(null);
  const [openTaskId, setOpenTaskId] = useState<string | null>(null);
  // Merge mode is scoped to a single thread group (guarantees same-thread / R1).
  const [mergeGroupKey, setMergeGroupKey] = useState<string | null>(null);
  const [mergeSel, setMergeSel] = useState<Set<string>>(new Set());
  const mergeWaitingOn = useMergeWaitingOn();

  // Apply a preset filter when the view is opened from a stats-strip sub-count.
  useEffect(() => {
    if (initialFilter === 'nudge') { setFollowUpOnly(true); setLateOnly(false); }
    else if (initialFilter === 'late') { setLateOnly(true); setFollowUpOnly(false); }
    else if (initialFilter === 'all') { setFollowUpOnly(false); setLateOnly(false); }
  }, [initialFilter]);

  // Auto-open a task's detail panel when deep-linked from the extension (?task=).
  useEffect(() => {
    if (initialOpenAwaitingId) setOpenTaskId(initialOpenAwaitingId);
  }, [initialOpenAwaitingId]);

  const allPending = useMemo(() => tasks.filter((t) => t.status === 'pending'), [tasks]);

  const enterMerge = (key: string) => { setMergeGroupKey(key); setMergeSel(new Set()); };
  const cancelMerge = () => { setMergeGroupKey(null); setMergeSel(new Set()); };
  // Compatibility bucket of the current selection — waiting-on merge only combines cards
  // that share a mergeKey (same person). Null = nothing selected yet (any mergeable card
  // may start a selection). This is what prevents building an invalid merge (the 400).
  const activeMergeKey = useMemo(() => {
    for (const t of allPending) if (mergeSel.has(t.id)) return t.mergeKey ?? null;
    return null;
  }, [allPending, mergeSel]);
  const canSelectForMerge = (task: Task) =>
    !!task.mergeKey && (activeMergeKey === null || task.mergeKey === activeMergeKey);
  const toggleSel = (id: string) =>
    setMergeSel((prev) => {
      const n = new Set(prev);
      if (n.has(id)) { n.delete(id); return n; }  // deselect always allowed
      const t = allPending.find((x) => x.id === id);
      if (!t || !t.mergeKey) return prev;          // not mergeable
      let active: string | null = null;
      for (const x of allPending) if (prev.has(x.id)) { active = x.mergeKey ?? null; break; }
      if (active !== null && t.mergeKey !== active) return prev;  // different person → block
      n.add(id);
      return n;
    });
  const doMerge = () => {
    const chosen = allPending.filter((t) => mergeSel.has(t.id));
    const commitmentIds = Array.from(
      new Set(chosen.map((t) => t.commitmentId).filter((x): x is string => !!x))
    );
    if (commitmentIds.length < 2) {
      toast.error('Select at least 2 linked waiting-on items to merge.');
      return;
    }
    mergeWaitingOn.mutate(commitmentIds, { onSuccess: cancelMerge });
  };

  const filtered = allPending.filter((t) => {
    if (followUpOnly && !getPillState(t)) return false;
    if (lateOnly && lateDays(t) === null) return false;
    if (audienceFilter !== 'all' && audienceFilter !== getAwaitingParty(t)) return false;
    if (dealFilter !== 'all') {
      const k = parseDealK(t);
      if (k == null) return false;
      if (dealFilter === '500plus' && k < 500) return false;
      if (dealFilter === '100to500' && (k < 100 || k >= 500)) return false;
      if (dealFilter === 'under100' && k >= 100) return false;
    }
    return true;
  }).sort((a, b) => {
    if (sortBy === 'due') {
      // Soonest effective due first; rows with no date at all sink to the bottom.
      const ad = effectiveDue(a)?.getTime() ?? Infinity;
      const bd = effectiveDue(b)?.getTime() ?? Infinity;
      if (ad !== bd) return ad - bd;
    }
    const aOld = (a.pendingSince ?? a.createdAt).getTime();
    const bOld = (b.pendingSince ?? b.createdAt).getTime();
    return aOld - bOld; // oldest first (default, and tiebreaker for equal due dates)
  });

  const followUpCount = allPending.filter((t) => getPillState(t) !== null).length;
  const lateCount = allPending.filter((t) => lateDays(t) !== null).length;

  // Group the awaiting rows by email/thread so a project's commitments show under one
  // subject header (with a link to the thread) instead of as N separate rows (item 6).
  const groupedByThread = (() => {
    const map = new Map<string, { key: string; subject: string; threadId?: string; tasks: Task[] }>();
    for (const t of filtered) {
      const key = t.sourceThreadId || t.sourceId || `task-${t.id}`;
      let g = map.get(key);
      if (!g) {
        g = { key, subject: t.sourceRef || 'Untitled email', threadId: t.sourceThreadId, tasks: [] };
        map.set(key, g);
      }
      g.tasks.push(t);
    }
    const groups = [...map.values()];
    if (sortBy === 'due') {
      // Order groups by their soonest effective due (keeps thread grouping intact).
      const groupDue = (g: { tasks: Task[] }) =>
        Math.min(...g.tasks.map((t) => effectiveDue(t)?.getTime() ?? Infinity));
      groups.sort((a, b) => groupDue(a) - groupDue(b));
    }
    return groups;
  })();

  const noFilterApplied =
    !followUpOnly && !lateOnly && audienceFilter === 'all' && dealFilter === 'all';

  const renderRow = (task: Task, selecting = false) => {
    const { who, what } = counterpartyTitle(task);
    const late = lateDays(task);
    const due = effectiveDue(task);
    const inferred = !task.dueDate && !!task.inferredDueDate;  // soft estimated date
    const selected = selecting && mergeSel.has(task.id);
    // In merge mode, a card that can't join the current selection (different person, or not
    // a waiting-on row) is greyed out + non-selectable — so an invalid merge can't be built.
    const mergeBlocked = selecting && !selected && !canSelectForMerge(task);

    return (
      <div key={task.id} className="group">
        <div
          className={cn(
            'relative rounded-lg border bg-card transition-colors',
            mergeBlocked ? 'opacity-50 cursor-not-allowed' : 'hover:bg-foreground/[0.02] cursor-pointer',
            selected ? 'border-togi-violet ring-1 ring-togi-violet/40 bg-togi-violet/[0.04]' : 'border-border',
          )}
          style={{ padding: '10px 12px' }}
          title={mergeBlocked ? 'Only cards waiting on the same person can be merged into one' : undefined}
          onClick={() => { if (selecting) { if (!mergeBlocked) toggleSel(task.id); } else setOpenTaskId(task.id); }}
        >
          <div className="flex items-center gap-3">
            {/* Grip */}
            <div className="flex-shrink-0 w-[18px] flex items-center justify-center text-muted-foreground/30">
              <GripVertical className="w-3.5 h-3.5" />
            </div>

            {/* Checkbox — completes the task, or selects it while in merge mode */}
            <div className="w-4 shrink-0 flex justify-center" onClick={(e) => e.stopPropagation()}>
              <Checkbox
                checked={selecting ? selected : false}
                disabled={mergeBlocked}
                onCheckedChange={() => { if (mergeBlocked) return; selecting ? toggleSel(task.id) : onTaskComplete?.(task.id); }}
                className={cn(
                  'w-4 h-4 border border-muted-foreground/40 shrink-0',
                  selecting ? 'rounded-sm' : 'rounded-full',
                )}
              />
            </div>

            {/* Title + subtitle — matches main dashboard two-line treatment */}
            <div className="flex-1 min-w-0 flex flex-col">
              <div className="flex items-center gap-2 min-w-0">
                <h3 className="text-sm font-medium text-foreground leading-snug truncate">
                  {task.title}
                </h3>
                {Array.isArray(task.atomicRecord) && task.atomicRecord.length > 1 && (
                  <span className="shrink-0 text-[10px] font-semibold text-muted-foreground/70 bg-muted/60 rounded px-1.5 py-0.5 whitespace-nowrap">
                    {task.atomicRecord.length} sub-actions
                  </span>
                )}
              </div>

              {/* Subtitle row: Person · action + lateness (vs due date) */}
              <div className="flex items-center gap-2 mt-0.5 min-w-0">
                <span className="text-[12px] text-muted-foreground truncate">
                  <span className="font-medium">{who}</span>
                  <span className="mx-1.5 text-muted-foreground/50">·</span>
                  {what || <span className="italic text-muted-foreground/50">Add what you're waiting on</span>}
                </span>
                {late !== null && (
                  <span className="text-[11px] tabular-nums text-red-700 font-semibold whitespace-nowrap">
                    {late}d late
                  </span>
                )}
              </div>
            </div>

            {/* Right-side metadata strip — matches main dashboard */}
            <div
              className="flex items-center shrink-0"
              style={{ width: 280, gap: 8 }}
              onClick={(e) => e.stopPropagation()}
            >
              <div style={{ display: 'flex', justifyContent: 'flex-end', flex: 1 }}>
                <RowActionButton
                  task={task}
                  onSend={() => toast.message('Send follow-up — backend wiring coming soon')}
                  onReview={() => toast.message('Review draft — backend wiring coming soon')}
                  onCompose={() => toast.message('Draft follow-up — backend wiring coming soon')}
                  onEscalate={() => setEscalationFor(task)}
                />
              </div>
              <div style={{ width: 56, display: 'flex', justifyContent: 'flex-end' }}>
                {task.dealValue && (
                  <span className="text-[11px] font-semibold text-muted-foreground whitespace-nowrap">
                    {task.dealValue}
                  </span>
                )}
              </div>
              <div style={{ width: 20, display: 'flex', justifyContent: 'center' }}>
                <SourceThreadIcon task={task} />
              </div>
              <div style={{ width: 20, display: 'flex', justifyContent: 'center' }}>
                {task.link ? (
                  <a
                    href={task.link}
                    target="_blank"
                    rel="noopener noreferrer"
                    title={task.linkLabel || task.link}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <Paperclip className="w-3.5 h-3.5 text-muted-foreground/70 hover:text-foreground" />
                  </a>
                ) : (
                  <Paperclip className="w-3.5 h-3.5 text-muted-foreground/30" />
                )}
              </div>
              <div style={{ width: 64, display: 'flex', justifyContent: 'flex-start' }}>
                <DueDateCell
                  task={task}
                  due={due}
                  inferred={inferred}
                  late={late}
                  onChange={(d) => onTaskUpdate?.({ ...task, dueDate: d })}
                />
              </div>
              <button
                onClick={(e) => {
                  e.stopPropagation();
                  onReactivatePending?.(task);
                  toast.success('Moved to focus.');
                }}
                className="flex items-center gap-1 text-xs font-medium text-muted-foreground/40 opacity-0 group-hover:opacity-100 hover:text-togi-sky transition-all shrink-0"
              >
                <Play className="w-3 h-3" />
                Mark active
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-0">
      {/* Header */}
      <div className="flex items-baseline gap-3 mb-2">
        {onBackToFocus && (
          <button
            onClick={onBackToFocus}
            className="flex items-center gap-1 text-[13px] font-medium text-togi-sky hover:underline transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Back
          </button>
        )}
        <span className="text-muted-foreground/30">·</span>
        <span className="text-[13px] font-semibold text-foreground">Awaiting Commitments</span>
        <span className="text-[12px] text-muted-foreground">
          Showing {filtered.length} of {allPending.length}
        </span>
      </div>

      {/* Filter row — quieter treatment */}
      <div className="flex items-center flex-wrap gap-x-1 gap-y-1 mb-4 pb-2 border-b border-border/40">
        <Filter className="w-3 h-3 text-muted-foreground/50 mr-1" />
        <FilterChip
          active={noFilterApplied}
          onClick={() => { setFollowUpOnly(false); setLateOnly(false); setAudienceFilter('all'); setDealFilter('all'); }}
        >
          All
        </FilterChip>
        <span className="text-muted-foreground/30 px-1">·</span>
        <FilterChip active={followUpOnly} onClick={() => setFollowUpOnly((v) => !v)}>
          Follow up required ({followUpCount})
        </FilterChip>
        <FilterChip active={lateOnly} onClick={() => setLateOnly((v) => !v)}>
          Late ({lateCount})
        </FilterChip>
        <span className="text-muted-foreground/30 px-1">·</span>
        <FilterChip active={audienceFilter === 'all'} onClick={() => setAudienceFilter('all')}>All people</FilterChip>
        <FilterChip active={audienceFilter === 'internal'} onClick={() => setAudienceFilter('internal')}>Internal</FilterChip>
        <FilterChip active={audienceFilter === 'external'} onClick={() => setAudienceFilter('external')}>External</FilterChip>
        <span className="text-muted-foreground/30 px-1">·</span>
        <FilterChip active={dealFilter === 'all'} onClick={() => setDealFilter('all')}>All deals</FilterChip>
        <FilterChip active={dealFilter === '500plus'} onClick={() => setDealFilter('500plus')}>$500K+</FilterChip>
        <FilterChip active={dealFilter === '100to500'} onClick={() => setDealFilter('100to500')}>$100K–$500K</FilterChip>
        <FilterChip active={dealFilter === 'under100'} onClick={() => setDealFilter('under100')}>&lt;$100K</FilterChip>

        {/* Sort control — right-aligned */}
        <div className="ml-auto flex items-center gap-1">
          <span className="text-[11px] text-muted-foreground/50">Sort:</span>
          <FilterChip active={sortBy === 'oldest'} onClick={() => setSortBy('oldest')}>Oldest</FilterChip>
          <FilterChip active={sortBy === 'due'} onClick={() => setSortBy('due')}>Due date</FilterChip>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <Clock className="w-8 h-8 text-muted-foreground/20 mb-3" />
          <p className="text-[13px] font-medium text-foreground/70">No awaiting commitments</p>
          <p className="text-[11px] text-muted-foreground mt-1">Items you're waiting on will appear here.</p>
        </div>
      ) : (
        <div className="space-y-4">
          {groupedByThread.map((g) => (
            <div key={g.key}>
              <div className="flex items-center gap-1.5 mb-1.5 px-1">
                <Mail className="w-3 h-3 text-muted-foreground/50 shrink-0" />
                <span
                  className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wide truncate"
                  title={g.subject}
                >
                  {g.subject}
                </span>
                {g.threadId && (
                  <a
                    href={`https://mail.google.com/mail/u/0/#all/${g.threadId}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    title="Open thread in Gmail"
                    className="shrink-0 text-muted-foreground/50 hover:text-foreground"
                  >
                    <ArrowUpRight className="w-3 h-3" />
                  </a>
                )}
                {/* Merge duplicates — combine multiple waiting-on rows for the same
                    counterparty in this thread into one (per-thread scope = R1). */}
                {mergeGroupKey === g.key ? (
                  <span className="ml-auto flex items-center gap-2 shrink-0">
                    <button
                      onClick={cancelMerge}
                      className="text-[11px] text-muted-foreground hover:text-foreground normal-case tracking-normal"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={doMerge}
                      disabled={g.tasks.filter((t) => mergeSel.has(t.id)).length < 2 || mergeWaitingOn.isPending}
                      className="text-[11px] font-semibold text-white px-2 py-0.5 rounded disabled:opacity-40 normal-case tracking-normal"
                      style={{ background: TOGI }}
                    >
                      Merge ({g.tasks.filter((t) => mergeSel.has(t.id)).length})
                    </button>
                  </span>
                ) : g.tasks.length >= 2 ? (
                  <button
                    onClick={() => enterMerge(g.key)}
                    className="ml-auto shrink-0 text-[11px] font-medium text-togi-sky hover:underline normal-case tracking-normal"
                    title="Combine duplicate waiting-on items from this thread into one"
                  >
                    Merge duplicates
                  </button>
                ) : null}
              </div>
              <div className="space-y-1.5">{g.tasks.map((t) => renderRow(t, mergeGroupKey === g.key))}</div>
            </div>
          ))}
        </div>
      )}

      {/* Escalation modal — UI only; selections are no-ops until backend ships */}
      <Dialog open={!!escalationFor} onOpenChange={(v) => !v && setEscalationFor(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Escalate this commitment</DialogTitle>
            <DialogDescription>
              Togi noticed {escalationFor?.followUpsSent ?? 3} follow-ups have gone
              unanswered. Pick a next move.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 mt-2">
            {[
              { key: 'manager', label: 'Loop in manager', hint: 'Forward thread + context to your manager' },
              { key: 'channel', label: 'Switch to phone / different channel', hint: 'Try a faster channel' },
              { key: 'requalify', label: 'Requalify deal', hint: 'Re-score the underlying opportunity' },
              { key: 'kill', label: 'Kill deal', hint: 'Close out and remove from pipeline' },
            ].map((opt) => (
              <div
                key={opt.key}
                className="flex items-center justify-between rounded-md border border-border p-3"
              >
                <div className="min-w-0">
                  <div className="text-[13px] font-medium text-foreground">{opt.label}</div>
                  <div className="text-[11px] text-muted-foreground">{opt.hint}</div>
                </div>
                <button
                  onClick={() => {
                    toast.message(`${opt.label} — backend wiring coming soon`);
                    setEscalationFor(null);
                  }}
                  className="ml-3 px-3 py-1 rounded text-[12px] font-semibold text-white"
                  style={{ background: TOGI }}
                >
                  Select
                </button>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>

      {/* Slide-over commitment detail panel */}
      <AnimatePresence>
        {openTaskId && (() => {
          const t = allPending.find((x) => x.id === openTaskId);
          if (!t) return null;
          return (
            <div
              className="fixed top-0 right-0 h-full z-40 shadow-2xl"
              onClick={(e) => e.stopPropagation()}
            >
              <CommitmentDetailPanel
                task={t}
                allTasks={tasks}
                onClose={() => setOpenTaskId(null)}
                onUpdate={(updated) => onTaskUpdate?.(updated)}
                onComplete={(id) => onTaskComplete?.(id)}
                onDelete={onTaskDelete}
                onEscalate={(task) => setEscalationFor(task)}
                onTaskEdit={(task) => { setOpenTaskId(null); onTaskEdit?.(task); }}
              />
            </div>
          );
        })()}
      </AnimatePresence>
    </div>
  );
}
