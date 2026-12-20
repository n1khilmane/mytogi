import { useState, useRef, useEffect, useCallback } from 'react';
import { useCreateTask, useTasks } from '@/hooks/useApi';
import { Task } from '@/types/task';
import { TaskChat } from './TaskChat';
import { KitSubtask } from './ExecutionPlan';
import { Calendar as CalendarWidget } from '@/components/ui/calendar';
import { cn } from '@/lib/utils';
import { motion, AnimatePresence } from 'framer-motion';
import { Button } from '@/components/ui/button';
import { EmailPreview } from './EmailPreview';
import { TaskCompletionConfirm } from './TaskCompletionConfirm';
import {
  FieldRow, InlineEditableText, InlineDate, InlineArea, InlineMinutes, InlineStatus,
} from '@/components/tasks/fields/InlineFields';
import {
  Brain,
  Mail,
  Pause,
  Check,
  Trash2,
  Calendar,
  ChevronDown,
  Plus,
  Eye,
  PenLine,
  Wand2,
  Link,
  Link2,
  Bell,
} from 'lucide-react';
import { LinkEditorForm } from './LinkEditorForm';
import { CommitmentPanel } from '@/components/commitment/CommitmentPanel';
import { getUiV14Enabled } from '@/components/commitment/v14';
import { toast } from 'sonner';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  TooltipProvider,
} from '@/components/ui/tooltip';

interface TaskDetailPanelProps {
  task: Task | null;
  open: boolean;
  onClose: () => void;
  onUpdate: (task: Task) => void;
  onOpenTask: (task: Task) => void;
  onComplete: (id: string) => void;
  onDelete?: (id: string) => void;
  /** Set the agenda position of a root task (manual ordering). */
  onSetAgendaPosition?: (taskId: string, position: number) => void;
  /** Contiguous agenda rank (matches the board's card #). Preferred over the raw
   *  stored agendaOrder, which can have gaps from completed/nested tasks. */
  displayNumber?: number;
}

// (mock deal/project + Kit-plan data removed — panel now renders real task fields)

function getCleanReasoning(reasoning: string, priority: number): string {
  const prefixPattern = new RegExp(`^Priority\\s+${priority}\\s*[—–-]\\s*`, 'i');
  return reasoning.replace(prefixPattern, '');
}

// --- Fox SVG icon ---

function FoxCircleIcon({ className, style }: { className?: string; style?: React.CSSProperties }) {
  return (
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 361 411" width={18} height={18} className={className} style={{ display: 'block', ...style }}>
      <g transform="translate(0,411) scale(0.1,-0.1)" fill="currentColor" stroke="none">
        <path d="M1748 3990 c-140 -128 -267 -340 -309 -515 -29 -123 -24 -277 14 -381 75 -213 228 -342 607 -514 192 -87 202 -92 280 -125 389 -167 637 -353 738 -552 50 -97 67 -173 67 -298 0 -66 -6 -145 -14 -175 -18 -76 -62 -213 -72 -224 -4 -5 -27 8 -51 27 -135 111 -299 129 -563 63 -166 -41 -242 -49 -407 -43 -210 7 -324 44 -464 148 -82 61 -169 185 -200 288 -24 78 -24 78 69 85 375 31 618 132 812 338 64 68 85 97 85 118 0 38 -19 51 -87 60 -63 8 -261 81 -416 154 -304 141 -503 314 -564 488 -47 134 -26 344 48 491 11 21 18 41 16 44 -9 9 -163 -50 -282 -107 -172 -83 -311 -182 -455 -322 -416 -407 -595 -1013 -469 -1593 19 -91 66 -244 78 -257 4 -5 15 40 24 100 22 137 58 253 113 365 49 99 130 227 144 227 5 0 16 -21 23 -47 8 -26 18 -48 23 -49 5 -2 25 22 44 53 70 114 201 234 344 318 l46 27 0 -56 c0 -31 4 -56 9 -56 5 0 30 9 56 21 110 49 252 58 603 38 156 -9 236 -9 348 0 81 7 148 10 151 8 9 -10 -114 -97 -191 -135 -170 -84 -371 -124 -710 -141 l-189 -10 -44 -43 c-177 -172 -276 -494 -245 -790 41 -380 244 -674 571 -826 235 -109 576 -127 894 -47 167 42 392 142 538 238 352 232 619 615 719 1031 131 546 1 1083 -362 1496 -160 182 -389 359 -683 526 -350 199 -507 348 -576 547 -13 37 -29 67 -35 67 -6 0 -41 -27 -76 -60z m43 -192 c42 -101 202 -252 379 -357 50 -30 94 -59 97 -64 8 -13 -246 -2 -315 13 -29 7 -56 9 -59 6 -13 -12 194 -273 286 -360 17 -17 31 -33 31 -37 0 -9 -80 6 -165 32 -94 28 -199 80 -262 128 -29 23 -53 37 -54 33 0 -4 0 -58 1 -119 1 -68 -3 -113 -9 -113 -14 0 -78 78 -111 136 -105 182 -65 452 99 671 25 34 51 63 57 63 6 0 18 -14 25 -32z m-625 -535 c-27 -90 -39 -220 -28 -305 5 -38 6 -68 4 -68 -3 0 -24 15 -47 34 l-42 35 -79 -65 c-117 -97 -118 -97 -88 -17 14 38 41 95 59 129 78 139 244 333 221 257z m104 -733 c41 -12 187 -87 237 -122 46 -31 46 -31 22 -41 -52 -19 -191 15 -243 61 -22 19 -76 101 -76 115 0 5 8 6 18 2 9 -4 28 -11 42 -15z"/>
      </g>
    </svg>
  );
}

// --- Subtask state helpers ---
type SubtaskDisplayState = 'review' | 'running' | 'proposed' | 'manual' | 'done';

function getDisplayState(st: KitSubtask): SubtaskDisplayState {
  if (st.status === 'done' || st.completed) return 'done';
  if (st.status === 'review') return 'review';
  if (st.status === 'running' || st.status === 'approved') return 'running';
  if (st.executor === 'agent' && st.status === 'pending') return 'proposed';
  return 'manual';
}

function getDisplayOrder(state: SubtaskDisplayState): number {
  switch (state) {
    case 'review': return 0;
    case 'running': return 1;
    case 'proposed': return 2;
    case 'manual': return 3;
    case 'done': return 4;
  }
}

// Consistent icon column width + gap used everywhere in the panel
const ICON_COL_W = 20;
const ICON_GAP = 10;

export function TaskDetailPanel({
  task,
  onClose,
  onUpdate,
  onDelete,
  onOpenTask,
  onComplete,
  onSetAgendaPosition,
  displayNumber,
}: TaskDetailPanelProps) {
  const [activeTab, setActiveTab] = useState<'details' | 'chat'>('details');
  const [editedNotes, setEditedNotes] = useState('');
  const [isEditingNotes, setIsEditingNotes] = useState(false);
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [editedTitle, setEditedTitle] = useState('');
  const [showPendingForm, setShowPendingForm] = useState(false);
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [pendingWhat, setPendingWhat] = useState('');
  const [kitSubtasks, setKitSubtasks] = useState<KitSubtask[]>([]);
  const [showPriorityStepper, setShowPriorityStepper] = useState(false);
  const [posInput, setPosInput] = useState('');
  const [showCompleted, setShowCompleted] = useState(false);
  const [expandedReviewId, setExpandedReviewId] = useState<string | null>(null);
  const [newSubtaskTitle, setNewSubtaskTitle] = useState('');
  const [showAddSubtask, setShowAddSubtask] = useState(false);
  const [showLinkEditor, setShowLinkEditor] = useState(false);
  const createTaskMutation = useCreateTask();
  const { data: allTasks } = useTasks();

  // Hierarchy: find parent and children
  const parentTask = task?.parentId && allTasks ? allTasks.find((t) => t.id === task.parentId) : null;
  const childTasks = task && allTasks ? allTasks.filter((t) => t.parentId === task.id).sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0)) : [];
  const [reasoningExpanded, setReasoningExpanded] = useState(false);
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const sourceEmailButtonRef = useRef<HTMLButtonElement>(null);
  const [showSourceEmail, setShowSourceEmail] = useState(false);

  useEffect(() => {
    if (task) {
      setActiveTab('details');
      setEditedNotes(task.notes || '');
      setIsEditingNotes(false);
      setIsEditingTitle(false);
      setEditedTitle(task.title || '');
      setShowPendingForm(false);
      setShowDeleteConfirm(false);
      setShowCompleted(false);
      setExpandedReviewId(null);
      setReasoningExpanded(false);
      setShowLinkEditor(false);
      setKitSubtasks([]);
    }
  }, [task]);

  const handleTransitionToReview = useCallback((id: string) => {
    setKitSubtasks(prev => prev.map(s => s.id === id ? { ...s, status: 'review' } : s));
  }, []);

  if (!task) return null;

  // Rollout 06: the v14 panel (localStorage `togi_ui_v14`). Same props, 380px.
  if (getUiV14Enabled()) {
    return (
      <CommitmentPanel
        task={task}
        allTasks={allTasks ?? []}
        onClose={onClose}
        onUpdate={onUpdate}
        onComplete={onComplete}
        onDelete={onDelete}
        onOpenTask={onOpenTask}
        onSetAgendaPosition={onSetAgendaPosition}
        displayNumber={displayNumber}
      />
    );
  }

  // Manual agenda position (replaces the old AI score badge). Roots show their
  // agenda #, children show their position within the parent, unordered → "N/A".
  const isRootTask = task.parentId == null;
  // Prefer the contiguous rank passed from the board; fall back to raw fields.
  const positionLabel = displayNumber != null
    ? String(displayNumber)
    : isRootTask
      ? (task.agendaOrder != null ? String(task.agendaOrder) : 'N/A')
      : String((task.childPosition ?? 0) + 1);
  // AI Reasoning shows the model's rationale only; the description is edited in Details.
  const rawReasoning = task.contextReasoning || '';
  const aiReasoning = getCleanReasoning(rawReasoning, task.priority);

  const sortedSubtasks = [...kitSubtasks].sort((a, b) => getDisplayOrder(getDisplayState(a)) - getDisplayOrder(getDisplayState(b)));
  const activeSubtasks = sortedSubtasks.filter(s => getDisplayState(s) !== 'done');
  const completedSubtasks = sortedSubtasks.filter(s => getDisplayState(s) === 'done');
  const proposedCount = kitSubtasks.filter(s => getDisplayState(s) === 'proposed').length;

  const handleApproveAll = () => {
    setKitSubtasks(prev => prev.map(s =>
      s.executor === 'agent' && s.status === 'pending' ? { ...s, status: 'running' } : s
    ));
    toast.success(`Approved ${proposedCount} agent tasks`);
  };

  const handleApproveOne = (id: string) => {
    setKitSubtasks(prev => prev.map(s => s.id === id ? { ...s, status: 'running' } : s));
    toast.success('Agent task approved — Kit is on it');
  };

  const handleAcceptReview = (id: string) => {
    setKitSubtasks(prev => prev.map(s => s.id === id ? { ...s, status: 'done', completed: true } : s));
    setExpandedReviewId(null);
    toast.success('Output accepted');
  };

  const handleReviseReview = (id: string) => {
    setKitSubtasks(prev => prev.map(s => s.id === id ? { ...s, status: 'running' } : s));
    setExpandedReviewId(null);
    toast('Sent back to Kit for revision');
  };

  const handleToggleManual = (id: string) => {
    setKitSubtasks(prev => prev.map(s => {
      if (s.id !== id) return s;
      const newCompleted = !s.completed;
      return { ...s, completed: newCompleted, status: newCompleted ? 'done' : 'pending' };
    }));
  };

  const handleAddSubtask = () => {
    const title = newSubtaskTitle.trim();
    if (!title) return;
    createTaskMutation.mutate({
      title,
      priority: task.priority,
      status: 'not-categorized',
      parentId: task.id,
      childPosition: childTasks.length,
    });
    setNewSubtaskTitle('');
    // Keep input open and focused so the user can rapid-fire multiple subtasks.
    // Press Escape (or blur with empty value) to close.
  };

  const handleSaveNotes = () => {
    onUpdate({ ...task, notes: editedNotes.trim() || undefined });
    if (!editedNotes.trim()) setIsEditingNotes(false);
  };

  return (
    <TooltipProvider delayDuration={200}>
      <motion.div
        initial={{ width: 0, opacity: 0 }}
        animate={{ width: 360, opacity: 1 }}
        exit={{ width: 0, opacity: 0 }}
        transition={{ duration: 0.3, ease: [0.25, 1, 0.5, 1] }}
        className="border-l border-border bg-card flex flex-col h-full shrink-0 overflow-hidden"
        style={{ fontFamily: "'DM Sans', 'Google Sans', sans-serif" }}
      >
        {/* ===== ZONE 1: HEADER (pinned) ===== */}
        <div style={{ padding: '14px 12px 12px 12px', borderBottom: '1px solid hsl(var(--border))' }}>
          {/* Fix C: align-items: center for vertical centering of badge with full title block */}
          <div className="flex items-center gap-3">
            <div className="flex-1 min-w-0">
              {isEditingTitle ? (
                <input
                  type="text"
                  autoFocus
                  value={editedTitle}
                  onChange={(e) => setEditedTitle(e.target.value)}
                  onBlur={() => {
                    const trimmed = editedTitle.trim();
                    if (trimmed && trimmed !== task.title) {
                      onUpdate({ ...task, title: trimmed });
                    } else {
                      setEditedTitle(task.title);
                    }
                    setIsEditingTitle(false);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      (e.target as HTMLInputElement).blur();
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      setEditedTitle(task.title);
                      setIsEditingTitle(false);
                    }
                  }}
                  className="w-full text-[16px] font-semibold leading-snug bg-transparent outline-none border-b border-togi-violet/40 focus:border-togi-violet"
                  style={{ color: '#0F172A' }}
                />
              ) : (
                <h2
                  className="text-[16px] font-semibold leading-snug line-clamp-2 cursor-text hover:bg-muted/40 rounded px-0.5 -mx-0.5 transition-colors"
                  style={{ color: '#0F172A' }}
                  onClick={() => { setEditedTitle(task.title); setIsEditingTitle(true); }}
                  title="Click to edit"
                >
                  {task.title}
                </h2>
              )}
            </div>

            {/* Agenda position badge — shows the task's # (or N/A); click to set the
                position for a root task (children reorder on the board). */}
            <Popover
              open={showPriorityStepper}
              onOpenChange={(o) => { setShowPriorityStepper(o); if (o) setPosInput(displayNumber != null ? String(displayNumber) : ''); }}
            >
              <PopoverTrigger asChild>
                <button
                  title={isRootTask ? 'Agenda position — click to set' : 'Position within parent'}
                  className="shrink-0 inline-flex items-center justify-center rounded-full font-bold text-[11px] tabular-nums transition-all px-2"
                  style={{
                    minWidth: 28,
                    height: 28,
                    backgroundColor: 'transparent',
                    border: '2px solid hsl(var(--muted-foreground))',
                    color: 'hsl(var(--muted-foreground))',
                  }}
                >
                  {positionLabel}
                </button>
              </PopoverTrigger>
              <PopoverContent className="w-auto p-3" align="end" side="bottom" sideOffset={6}>
                {isRootTask && onSetAgendaPosition ? (
                  <div className="flex flex-col gap-2" style={{ width: 190 }}>
                    <p className="text-[12px] font-medium text-foreground">Set agenda position</p>
                    <div className="flex items-center gap-2">
                      <span className="text-[12px] text-muted-foreground">#</span>
                      <input
                        type="number"
                        min={1}
                        value={posInput}
                        onChange={(e) => setPosInput(e.target.value)}
                        className="w-16 h-8 text-center text-[13px] rounded border border-border bg-background tabular-nums"
                      />
                      <button
                        onClick={() => {
                          const n = parseInt(posInput, 10);
                          if (Number.isFinite(n) && n >= 1) {
                            onSetAgendaPosition(task.id, n);
                            setShowPriorityStepper(false);
                          }
                        }}
                        className="h-8 px-3 rounded bg-[hsl(var(--togi-violet))] text-white text-[12px] font-medium hover:opacity-90"
                      >
                        Set
                      </button>
                    </div>
                    <p className="text-[11px] text-muted-foreground leading-snug">1 = top of your agenda. Others shift down.</p>
                  </div>
                ) : (
                  <p className="text-[12px] text-muted-foreground" style={{ maxWidth: 200 }}>
                    {isRootTask
                      ? 'This task has no agenda position yet — order it from the board or the reorder wheel.'
                      : 'Position within its parent. Reorder subtasks by dragging on the board.'}
                  </p>
                )}
              </PopoverContent>
            </Popover>
          </div>

          {/* Tab strip */}
          <div className="flex mt-3 border-b border-border" style={{ marginLeft: -12, marginRight: -12, paddingLeft: 12 }}>
            {(['details', 'chat'] as const).map((tab) => (
              <button
                key={tab}
                onClick={() => setActiveTab(tab)}
                className={cn(
                  'text-[12px] font-medium pb-2 mr-4 transition-colors border-b-2 -mb-px capitalize',
                  activeTab === tab
                    ? 'border-violet-600 text-foreground'
                    : 'border-transparent text-muted-foreground hover:text-foreground',
                )}
              >
                {tab === 'details' ? 'Details' : 'Chat'}
              </button>
            ))}
          </div>
        </div>

        {/* ===== ZONE 2: SCROLLABLE MIDDLE (details tab) ===== */}
        {activeTab === 'details' && (
        <div className="flex-1 overflow-y-auto pb-4" style={{ paddingLeft: 12, paddingRight: 12 }}>
          {/* Pending completion-confirm (Ch2/Ch3) attached to this task — not a standalone item. */}
          <div className="mt-3 empty:hidden"><TaskCompletionConfirm commitmentId={task.commitmentId} /></div>
          {/* --- Section A: Context Card --- */}
          <div className="rounded-[10px] pt-[10px]" style={{ backgroundColor: 'rgba(124, 92, 252, 0.04)', paddingBottom: 8, marginTop: 12, paddingLeft: 10, paddingRight: 10 }}>
            {/* Fix K: uniform 10px gap between elements */}
            <div className="flex flex-col" style={{ gap: 10 }}>

              {/* Deal anchor removed — real deal value is shown in the Details section below. */}

              {/* Fix B & D: AI Reasoning — consistent icon column, Lucide Brain */}
              {aiReasoning && (
                <div className="flex items-start" style={{ gap: ICON_GAP }}>
                  <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, marginTop: 2 }}>
                    <Brain size={16} style={{ color: '#8B7AD6', opacity: 0.7 }} />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p
                      className={cn('text-[12px] leading-snug', !reasoningExpanded && 'line-clamp-4')}
                      style={{ color: 'rgba(107, 90, 207, 0.85)', fontWeight: 400 }}
                    >
                      {(() => {
                        const dotIdx = aiReasoning.indexOf('.');
                        if (dotIdx === -1) return <span style={{ fontWeight: 600 }}>{aiReasoning}</span>;
                        const first = aiReasoning.slice(0, dotIdx + 1);
                        const rest = aiReasoning.slice(dotIdx + 1);
                        return <><span style={{ fontWeight: 600 }}>{first}</span>{rest}</>;
                      })()}
                    </p>
                    {aiReasoning.length > 180 && (
                      <button
                        onClick={() => setReasoningExpanded(!reasoningExpanded)}
                        className="text-[11px] font-medium mt-0.5"
                        style={{ color: '#7C5CFC' }}
                      >
                        {reasoningExpanded ? 'Show less' : 'Show more'}
                      </button>
                    )}
                  </div>
                </div>
              )}

              {/* Attached link — consistent icon column */}
              <div className="flex items-start" style={{ gap: ICON_GAP }}>
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, marginTop: 2 }}>
                  <Link2 size={14} style={{ color: task.link ? '#7C5CFC' : '#94A3B8', opacity: task.link ? 0.9 : 0.7 }} />
                </div>
                <div className="flex-1 min-w-0">
                  {showLinkEditor ? (
                    <LinkEditorForm
                      initialLink={task.link}
                      initialLabel={task.linkLabel}
                      showRemove
                      onSave={(link, linkLabel) => {
                        onUpdate({ ...task, link, linkLabel });
                        setShowLinkEditor(false);
                      }}
                      onCancel={() => setShowLinkEditor(false)}
                    />
                  ) : task.link ? (
                    <div className="flex items-center" style={{ gap: 8 }}>
                      <a
                        href={task.link}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-[12px] truncate hover:underline"
                        style={{ color: '#7C5CFC', maxWidth: '60%' }}
                        title={task.link}
                      >
                        {task.linkLabel || task.link}
                      </a>
                      <button
                        onClick={() => setShowLinkEditor(true)}
                        className="text-[11px]"
                        style={{ color: '#94A3B8' }}
                      >
                        Edit
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setShowLinkEditor(true)}
                      className="text-[12px] italic"
                      style={{ color: '#94A3B8' }}
                    >
                      Add link…
                    </button>
                  )}
                </div>
              </div>

              {/* Fix B: Notes — consistent icon column */}
              <div className="flex items-center" style={{ gap: ICON_GAP }}>
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                  <PenLine size={14} style={{ color: '#94A3B8' }} />
                </div>
                <div className="flex-1 min-w-0">
                  {isEditingNotes ? (
                    <textarea
                      ref={notesRef}
                      value={editedNotes}
                      onChange={(e) => setEditedNotes(e.target.value)}
                      onBlur={handleSaveNotes}
                      autoFocus
                      placeholder="Add note…"
                      className="w-full min-h-[48px] resize-none border-none bg-transparent text-[12px] italic outline-none focus:ring-0"
                      style={{ color: '#64748B' }}
                    />
                  ) : editedNotes ? (
                    <div>
                      <p className="text-[12px] italic" style={{ color: '#64748B' }}>{editedNotes}</p>
                      <button
                        onClick={() => setIsEditingNotes(true)}
                        className="text-[11px] mt-0.5"
                        style={{ color: '#94A3B8' }}
                      >
                        Edit
                      </button>
                    </div>
                  ) : (
                    <button
                      onClick={() => setIsEditingNotes(true)}
                      className="text-[12px] italic"
                      style={{ color: '#94A3B8' }}
                    >
                      Add note…
                    </button>
                  )}
                </div>
              </div>

              {/* Bug 12: Schedule — inline calendar so the user doesn't need to
                  close the panel to change the due date. */}
              <div className="flex items-center" style={{ gap: ICON_GAP }}>
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                  <Calendar size={14} style={{ color: '#94A3B8' }} />
                </div>
                <div className="flex-1 min-w-0 flex items-center gap-2">
                  <Popover>
                    <PopoverTrigger asChild>
                      <button
                        className="text-[12px] hover:underline text-left"
                        style={{ color: task.dueDate ? '#64748B' : '#94A3B8' }}
                        title="Set due date"
                      >
                        {task.dueDate
                          ? task.dueDate.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
                          : 'Set due date'}
                      </button>
                    </PopoverTrigger>
                    <PopoverContent className="w-auto p-0" align="start" side="bottom" sideOffset={4} collisionPadding={12}>
                      <div className="p-3">
                        <CalendarWidget
                          mode="single"
                          selected={task.dueDate}
                          onSelect={(date) => onUpdate({ ...task, dueDate: date ?? undefined })}
                          className="rounded-md"
                        />
                      </div>
                    </PopoverContent>
                  </Popover>
                  {task.dueDate && (
                    <button
                      onClick={() => onUpdate({ ...task, dueDate: undefined })}
                      className="text-[10px] text-muted-foreground hover:text-foreground"
                      title="Clear due date"
                    >
                      Clear
                    </button>
                  )}
                </div>
              </div>

              {/* Source email — only for email-sourced tasks with a known thread */}
              {task.source === 'email' && task.sourceThreadId && (
                <div className="flex items-center" style={{ gap: ICON_GAP }}>
                  <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                    <Mail size={14} style={{ color: '#94A3B8' }} />
                  </div>
                  <div className="flex-1 min-w-0">
                    <button
                      ref={sourceEmailButtonRef}
                      onClick={() => setShowSourceEmail(true)}
                      className="text-left w-full truncate text-[12px] hover:underline"
                      style={{ color: '#64748B' }}
                      title="View full email thread"
                    >
                      {task.sourceSubject ?? task.sourceRef ?? 'View email thread'}
                      {task.sourceSender && (
                        <span style={{ color: '#94A3B8' }}> · {task.sourceSender}</span>
                      )}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* --- DETAILS — real editable metadata (shared InlineFields, consistent with awaiting) --- */}
          <div style={{ height: 1, backgroundColor: 'hsl(var(--border))', marginTop: 12 }} />
          <section className="mt-3">
            <div className="text-[10px] uppercase tracking-wider font-semibold text-muted-foreground/70 mb-1.5">Details</div>
            <FieldRow label="Description">
              <InlineEditableText value={task.description} placeholder="Add a description…" multiline onSave={(v) => onUpdate({ ...task, description: v })} />
            </FieldRow>
            <FieldRow label="Reminder">
              <InlineDate value={task.reminderDate} placeholder="Set reminder" icon={Bell} onChange={(d) => onUpdate({ ...task, reminderDate: d })} />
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
            {task.dealValue && (
              <FieldRow label="Deal value">
                <span className="text-[12px] text-foreground">{task.dealValue}</span>
              </FieldRow>
            )}
          </section>

          {/* --- Section: Parent / Subtasks --- */}
          <div style={{ height: 1, backgroundColor: 'hsl(var(--border))', marginTop: 12 }} />
          <div className="flex flex-col" style={{ marginTop: 12, marginBottom: 4, gap: 4 }}>
            {parentTask && (
              <button
                onClick={() => onOpenTask(parentTask)}
                className="flex items-center py-1 group text-left hover:bg-accent/50 rounded -mx-1 px-1 transition-colors"
                style={{ gap: ICON_GAP }}
              >
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                  <Link size={12} style={{ color: '#94A3B8' }} />
                </div>
                <span className="text-[11px] font-medium" style={{ color: '#94A3B8' }}>Parent:</span>
                <span className="text-[12px] font-medium truncate" style={{ color: '#475569' }}>
                  {parentTask.title}
                </span>
              </button>
            )}
            <div>
              <div className="flex items-center py-1" style={{ gap: ICON_GAP }}>
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                  <ChevronDown size={12} style={{ color: '#94A3B8' }} />
                </div>
                <span className="text-[11px] font-semibold" style={{ color: '#94A3B8' }}>
                  Subtasks ({childTasks.length})
                </span>
              </div>
              {childTasks.map((child) => (
                // Circle = complete/reopen toggle (same handler as the list card's circle);
                // title = open the child. This used to be ONE button that opened the child,
                // so "checking" a subtask navigated to it instead of completing it.
                <div
                  key={child.id}
                  className="flex items-center py-1 group hover:bg-accent/50 rounded -mx-1 px-1 transition-colors w-full"
                  style={{ gap: ICON_GAP, paddingLeft: ICON_COL_W + ICON_GAP + 4 }}
                >
                  <button
                    type="button"
                    onClick={() => onComplete(child.id)}
                    title={child.status === 'completed' ? 'Reopen subtask' : 'Complete subtask'}
                    className="w-3.5 h-3.5 rounded-full border-[1.5px] flex items-center justify-center shrink-0"
                    style={{
                      borderColor: child.status === 'completed' ? '#7C5CFC' : '#CBD5E1',
                      backgroundColor: child.status === 'completed' ? '#7C5CFC' : 'transparent',
                    }}
                  >
                    {child.status === 'completed' && <Check size={8} style={{ color: 'white' }} />}
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenTask(child)}
                    className="text-[12px] flex-1 truncate text-left"
                    style={{
                      color: child.status === 'completed' ? '#94A3B8' : '#1E293B',
                      textDecoration: child.status === 'completed' ? 'line-through' : 'none',
                    }}
                  >
                    {child.title}
                  </button>
                </div>
              ))}
              {showAddSubtask ? (
                <div className="flex items-center py-1" style={{ gap: ICON_GAP, paddingLeft: ICON_COL_W + ICON_GAP + 4 }}>
                  <div className="w-3.5 h-3.5 rounded-full border-[1.5px] shrink-0" style={{ borderColor: '#CBD5E1' }} />
                  <input
                    type="text"
                    value={newSubtaskTitle}
                    onChange={(e) => setNewSubtaskTitle(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') handleAddSubtask();
                      if (e.key === 'Escape') { setShowAddSubtask(false); setNewSubtaskTitle(''); }
                    }}
                    onBlur={() => { if (!newSubtaskTitle.trim()) setShowAddSubtask(false); }}
                    placeholder="Subtask title…"
                    className="flex-1 text-[12px] bg-transparent border-none outline-none"
                    style={{ color: '#1E293B' }}
                    autoFocus
                  />
                </div>
              ) : (
                <button
                  onClick={() => setShowAddSubtask(true)}
                  className="flex items-center py-1 group"
                  style={{ gap: ICON_GAP, paddingLeft: ICON_COL_W + ICON_GAP + 4 }}
                >
                  <Plus size={12} style={{ color: '#94A3B8' }} />
                  <span className="text-[12px]" style={{ color: '#94A3B8' }}>Add subtask…</span>
                </button>
              )}
            </div>
          </div>

          {/* --- Section C: Execution Plan (Kit AI) --- */}
          {kitSubtasks.length > 0 && (<>
          <div style={{ height: 1, backgroundColor: 'hsl(var(--border))', marginTop: 12 }} />
          <div style={{ marginTop: 12 }} className="pb-4">
            {/* Section header */}
            <div className="flex items-center justify-between" style={{ marginBottom: 10 }}>
              <div className="flex items-center" style={{ gap: ICON_GAP }}>
                <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W }}>
                  <FoxCircleIcon style={{ color: '#F97316' }} />
                </div>
                <span className="text-[13px] font-semibold" style={{ color: '#475569' }}>
                  Execution Plan
                </span>
              </div>
              {proposedCount > 0 && (
                <button
                  onClick={handleApproveAll}
                  className="text-[11px] transition-colors hover:opacity-80"
                  style={{ color: '#F97316', fontWeight: 500 }}
                >
                  Approve all
                </button>
              )}
            </div>

            {/* Subtask list — 10px gap between rows */}
            <div className="flex flex-col" style={{ gap: 2 }}>
              {activeSubtasks.map((st) => {
                const state = getDisplayState(st);
                return (
                  <SubtaskRow
                    key={st.id}
                    subtask={st}
                    state={state}
                    isReviewExpanded={expandedReviewId === st.id}
                    onToggleReview={() => setExpandedReviewId(expandedReviewId === st.id ? null : st.id)}
                    onApprove={() => handleApproveOne(st.id)}
                    onAccept={() => handleAcceptReview(st.id)}
                    onRevise={() => handleReviseReview(st.id)}
                    onToggleManual={() => handleToggleManual(st.id)}
                    onTransitionToReview={() => handleTransitionToReview(st.id)}
                  />
                );
              })}

              {/* Completed toggle */}
              {completedSubtasks.length > 0 && (
                <div style={{ paddingLeft: ICON_COL_W + ICON_GAP }}>
                  <button
                    onClick={() => setShowCompleted(!showCompleted)}
                    className="text-[11px] font-medium py-1"
                    style={{ color: '#94A3B8' }}
                  >
                    {showCompleted ? 'Hide completed' : `Show completed (${completedSubtasks.length})`}
                  </button>
                  {showCompleted && (
                    <div className="flex flex-col mt-1" style={{ gap: 2 }}>
                      {completedSubtasks.map((st) => (
                        <SubtaskRow
                          key={st.id}
                          subtask={st}
                          state="done"
                          isReviewExpanded={false}
                          onToggleReview={() => {}}
                          onApprove={() => {}}
                          onAccept={() => {}}
                          onRevise={() => {}}
                          onToggleManual={() => handleToggleManual(st.id)}
                          onTransitionToReview={() => {}}
                        />
                      ))}
                    </div>
                  )}
                </div>
              )}

            </div>

          </div>
          </>)}
        </div>
        )}

        {/* ===== CHAT TAB ===== */}
        {activeTab === 'chat' && (
          <div className="flex-1 min-h-0 flex flex-col">
            <TaskChat key={task.id} task={task} />
          </div>
        )}

        {/* ===== ZONE 3: ACTION BAR (pinned bottom) ===== */}
        <div className="py-[10px] border-t flex items-center" style={{ borderColor: 'hsl(var(--border))', paddingLeft: 12, paddingRight: 12 }}>
          {/* Complete */}
          <Tooltip>
            <TooltipTrigger asChild>
              <button
                onClick={() => { onComplete(task.id); toast.success('Commitment completed'); }}
                className="p-1.5 rounded-md transition-all"
              >
                <Check className="w-5 h-5 transition-colors" style={{ color: '#94A3B8' }}
                  onMouseEnter={(e) => { (e.target as SVGElement).style.color = '#10B981'; }}
                  onMouseLeave={(e) => { (e.target as SVGElement).style.color = '#94A3B8'; }}
                />
              </button>
            </TooltipTrigger>
            <TooltipContent side="top" sideOffset={6} className="text-[10px] px-2 py-1 rounded" style={{ backgroundColor: '#1E293B', color: 'white' }}>
              Complete
            </TooltipContent>
          </Tooltip>

          {/* Pending */}
          <Popover open={showPendingForm} onOpenChange={setShowPendingForm}>
            <Tooltip>
              <TooltipTrigger asChild>
                <PopoverTrigger asChild>
                  <button className="p-1.5 rounded-md transition-all">
                    <Pause className="w-5 h-5 transition-colors" style={{ color: '#94A3B8' }}
                      onMouseEnter={(e) => { (e.target as SVGElement).style.color = '#F59E0B'; }}
                      onMouseLeave={(e) => { (e.target as SVGElement).style.color = '#94A3B8'; }}
                    />
                  </button>
                </PopoverTrigger>
              </TooltipTrigger>
              <TooltipContent side="top" sideOffset={6} className="text-[10px] px-2 py-1 rounded" style={{ backgroundColor: '#1E293B', color: 'white' }}>
                Mark Pending
              </TooltipContent>
            </Tooltip>
            <PopoverContent className="w-72 p-3" align="start" side="top" sideOffset={8}>
              <div className="space-y-2.5">
                <p className="text-[11px] text-muted-foreground">What and who is this waiting on?</p>
                <input
                  type="text"
                  value={pendingWhat}
                  onChange={(e) => setPendingWhat(e.target.value)}
                  placeholder="e.g., James Chen — API integration review"
                  className="w-full text-[12px] bg-muted/30 rounded-md px-3 py-2 border border-border outline-none placeholder:text-muted-foreground/40 focus:ring-1 focus:ring-ring"
                  autoFocus
                />
                <div className="flex items-center gap-2">
                  <Button size="sm" className="h-7 text-[11px] px-3" onClick={() => {
                    const now = new Date();
                    const parts = pendingWhat.trim().split(/\s*[—–-]\s*/);
                    const who = parts.length > 1 ? parts[0] : '';
                    const what = parts.length > 1 ? parts.slice(1).join(' — ') : pendingWhat.trim();
                    onUpdate({
                      ...task,
                      status: 'pending',
                      pendingSince: now,
                      blocker: {
                        text: what || 'Pending action',
                        personName: who || undefined,
                        personInitials: who ? who.split(/\s+/).map(w => w[0]).join('').toUpperCase().slice(0, 2) : undefined,
                        setAt: now,
                      },
                    });
                    toast.success('Moved to pending.');
                    setShowPendingForm(false);
                    setPendingWhat('');
                    onClose();
                  }}>
                    Confirm
                  </Button>
                  <button onClick={() => { setShowPendingForm(false); setPendingWhat(''); }} className="text-[11px] text-muted-foreground hover:text-foreground transition-colors">
                    Cancel
                  </button>
                </div>
              </div>
            </PopoverContent>
          </Popover>

          {/* Divider */}
          <div style={{ width: 1, height: 16, backgroundColor: 'hsl(var(--border))', marginLeft: 12, marginRight: 12 }} />

          {/* Delete */}
          <Popover open={showDeleteConfirm} onOpenChange={setShowDeleteConfirm}>
            <Tooltip>
              <TooltipTrigger asChild>
                <PopoverTrigger asChild>
                  <button className="p-1.5 rounded-md transition-all">
                    <Trash2
                      className="w-[18px] h-[18px] transition-all"
                      style={{ color: '#94A3B8', opacity: 0.5 }}
                      onMouseEnter={(e) => { const el = e.currentTarget; el.style.color = '#EF4444'; el.style.opacity = '1'; }}
                      onMouseLeave={(e) => { const el = e.currentTarget; el.style.color = '#94A3B8'; el.style.opacity = '0.5'; }}
                    />
                  </button>
                </PopoverTrigger>
              </TooltipTrigger>
              <TooltipContent side="top" sideOffset={6} className="text-[10px] px-2 py-1 rounded" style={{ backgroundColor: '#1E293B', color: 'white' }}>
                Delete
              </TooltipContent>
            </Tooltip>
            <PopoverContent className="w-auto p-3" align="end" side="top" sideOffset={8}>
              <div className="space-y-2">
                <p className="text-[12px] font-medium" style={{ color: '#1E293B' }}>Delete this commitment?</p>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="destructive" className="h-7 text-[11px] px-3" onClick={() => {
                    if (onDelete) {
                      onDelete(task.id);
                    } else {
                      toast.success('Commitment deleted');
                    }
                    setShowDeleteConfirm(false);
                    onClose();
                  }}>
                    Delete
                  </Button>
                  <button onClick={() => setShowDeleteConfirm(false)} className="text-[11px] text-muted-foreground hover:text-foreground transition-colors">
                    Cancel
                  </button>
                </div>
              </div>
            </PopoverContent>
          </Popover>
        </div>
      </motion.div>
      {task?.source === 'email' && task.sourceThreadId && (
        <EmailPreview
          threadId={task.sourceThreadId}
          sourceRef={task.sourceSubject ?? task.sourceRef}
          anchorRef={sourceEmailButtonRef as React.RefObject<HTMLElement>}
          open={showSourceEmail}
          onClose={() => setShowSourceEmail(false)}
          initialFullThread
        />
      )}
    </TooltipProvider>
  );
}

// ===== SUBTASK ROW COMPONENT =====

interface SubtaskRowProps {
  subtask: KitSubtask;
  state: SubtaskDisplayState;
  isReviewExpanded: boolean;
  onToggleReview: () => void;
  onApprove: () => void;
  onAccept: () => void;
  onRevise: () => void;
  onToggleManual: () => void;
  onTransitionToReview: () => void;
}

function SubtaskRow({ subtask, state, isReviewExpanded, onToggleReview, onApprove, onAccept, onRevise, onToggleManual, onTransitionToReview }: SubtaskRowProps) {
  const [showReviseInput, setShowReviseInput] = useState(false);
  const [reviseFeedback, setReviseFeedback] = useState('');
  const [isHovered, setIsHovered] = useState(false);
  const [isIconHovered, setIsIconHovered] = useState(false);

  const [progress, setProgress] = useState(0);
  const [secondsLeft, setSecondsLeft] = useState(60);
  const [transitioning, setTransitioning] = useState(false);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (state === 'running') {
      const startProgress = Math.random() * 0.3 + 0.1;
      const totalSeconds = 60;
      const startSeconds = Math.round(totalSeconds * (1 - startProgress));
      setProgress(startProgress);
      setSecondsLeft(startSeconds);

      timerRef.current = setInterval(() => {
        setSecondsLeft(prev => {
          if (prev <= 1) {
            if (timerRef.current) clearInterval(timerRef.current);
            setProgress(1);
            setTimeout(() => {
              setTransitioning(true);
              setTimeout(() => {
                onTransitionToReview();
                setTransitioning(false);
              }, 300);
            }, 300);
            return 0;
          }
          const newSecs = prev - 1;
          setProgress(p => Math.min(1, p + (1 / totalSeconds)));
          return newSecs;
        });
      }, 1000);
    }

    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [state]);// eslint-disable-line react-hooks/exhaustive-deps

  const formatCountdown = (secs: number) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    if (m > 0) return `~${m}m ${s.toString().padStart(2, '0')}s`;
    return `~${s}s`;
  };

  // Description text left padding = icon column + gap
  const descPaddingLeft = ICON_COL_W + ICON_GAP;

  return (
    <div
      className={cn('rounded-md transition-all relative overflow-hidden', transitioning && 'opacity-60')}
      onMouseEnter={() => setIsHovered(true)}
      onMouseLeave={() => setIsHovered(false)}
    >
      {/* Progress bar fill for running state */}
      {state === 'running' && (
        <div
          className="absolute inset-0 rounded-md transition-[width] duration-1000 linear pointer-events-none"
          style={{
            backgroundColor: 'rgba(249, 115, 22, 0.08)',
            width: `${progress * 100}%`,
          }}
        />
      )}

      {/* Fix F: align-items: flex-start, icon has margin-top: 3px to align with first line */}
      <div className="flex items-start p-2 relative z-10" style={{ gap: ICON_GAP }}>
        {/* State icon — 20px container, pinned to first line */}

        {/* Proposed — fox head, clickable with hover circle */}
        {state === 'proposed' && (
          <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, height: ICON_COL_W, marginTop: 3 }}>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={onApprove}
                  onMouseEnter={() => setIsIconHovered(true)}
                  onMouseLeave={() => setIsIconHovered(false)}
                  className="shrink-0 flex items-center justify-center cursor-pointer rounded-full transition-all"
                  style={{
                    width: 24,
                    height: 24,
                    backgroundColor: isIconHovered ? 'rgba(249, 115, 22, 0.1)' : 'transparent',
                    transform: isIconHovered ? 'translateY(-1px)' : 'none',
                    boxShadow: isIconHovered ? '0 2px 6px rgba(249, 115, 22, 0.25)' : 'none',
                  }}
                >
                  <Wand2
                    size={16}
                    className="transition-opacity"
                    style={{ color: '#F97316', opacity: isIconHovered ? 0.9 : 1 }}
                  />
                </button>
              </TooltipTrigger>
              <TooltipContent side="top" sideOffset={6} className="text-[10px] px-2 py-1 rounded" style={{ backgroundColor: '#1E293B', color: 'white' }}>
                Approve
              </TooltipContent>
            </Tooltip>
          </div>
        )}

        {/* In-Progress — pulsing dot, not clickable, no hover circle */}
        {state === 'running' && (
          <div
            className="shrink-0 flex items-center justify-center rounded-full"
            style={{ width: ICON_COL_W, height: ICON_COL_W, backgroundColor: '#F97316', marginTop: 3 }}
          >
            <div
              className="w-1.5 h-1.5 rounded-full bg-white"
              style={{ animation: 'pulse-dot 1.5s ease-in-out infinite' }}
            />
          </div>
        )}

        {/* Awaiting Review — eye icon, clickable with hover circle */}
        {state === 'review' && (
          <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, height: ICON_COL_W, marginTop: 3 }}>
            <Tooltip>
              <TooltipTrigger asChild>
                <button
                  onClick={onToggleReview}
                  onMouseEnter={() => setIsIconHovered(true)}
                  onMouseLeave={() => setIsIconHovered(false)}
                  className="shrink-0 flex items-center justify-center cursor-pointer rounded-full transition-all"
                  style={{
                    width: 24,
                    height: 24,
                    backgroundColor: isIconHovered ? 'rgba(217, 119, 6, 0.1)' : 'transparent',
                    transform: isIconHovered ? 'translateY(-1px)' : 'none',
                    boxShadow: isIconHovered ? '0 2px 6px rgba(217, 119, 6, 0.25)' : 'none',
                  }}
                >
                  <Eye
                    size={16}
                    className="transition-opacity"
                    style={{ color: '#D97706', opacity: isIconHovered ? 0.9 : 1 }}
                  />
                </button>
              </TooltipTrigger>
              <TooltipContent side="top" sideOffset={6} className="text-[10px] px-2 py-1 rounded" style={{ backgroundColor: '#1E293B', color: 'white' }}>
                Review
              </TooltipContent>
            </Tooltip>
          </div>
        )}

        {/* Completed — 16px green check in 20px container */}
        {state === 'done' && (
          <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, height: ICON_COL_W, marginTop: 3 }}>
            <div
              className="w-4 h-4 rounded-full flex items-center justify-center"
              style={{ backgroundColor: 'rgba(16, 185, 129, 0.25)' }}
            >
              <Check className="w-3 h-3" style={{ color: '#10B981' }} />
            </div>
          </div>
        )}

        {/* Manual — 16px empty circle in 20px container */}
        {state === 'manual' && (
          <div className="shrink-0 flex items-center justify-center" style={{ width: ICON_COL_W, height: ICON_COL_W, marginTop: 3 }}>
            <button
              onClick={onToggleManual}
              className="w-4 h-4 rounded-full border-[1.5px] flex items-center justify-center transition-colors hover:border-muted-foreground"
              style={{ borderColor: '#CBD5E1' }}
            />
          </div>
        )}

        {/* Title + description */}
        <div className="flex-1 min-w-0" style={{ marginTop: 3 }}>
          <span
            className={cn(
              'text-[12px] leading-snug block',
              state === 'done' ? 'line-through opacity-55' : 'font-medium'
            )}
            style={{ color: '#1E293B' }}
          >
            {subtask.title}
          </span>
          {/* In-progress description always visible */}
          {state === 'running' && subtask.agentDescription && (
            <p className="text-[11px] leading-snug mt-0.5 line-clamp-2" style={{ color: '#94A3B8' }}>
              {subtask.agentDescription}
            </p>
          )}
        </div>

        {/* Countdown timer for running state */}
        {state === 'running' && secondsLeft > 0 && (
          <span
            className="text-[11px] font-medium shrink-0 tabular-nums"
            style={{ color: '#94A3B8', fontVariantNumeric: 'tabular-nums', marginTop: 3 }}
          >
            {formatCountdown(secondsLeft)}
          </span>
        )}
      </div>

      {/* Hover-reveal description for proposed and review states */}
      {(state === 'proposed' || state === 'review') && subtask.agentDescription && (
        <div
          className="overflow-hidden"
          style={{
            maxHeight: isHovered ? 48 : 0,
            opacity: isHovered ? 1 : 0,
            transition: 'max-height 0.35s cubic-bezier(0.25,0.1,0.25,1), opacity 0.3s cubic-bezier(0.25,0.1,0.25,1)',
          }}
        >
          <p className="text-[11px] leading-snug pb-1.5 line-clamp-2" style={{ color: '#94A3B8', paddingLeft: descPaddingLeft + 8, paddingRight: 8 }}>
            {subtask.agentDescription}
          </p>
        </div>
      )}

      {/* Review expanded output */}
      <AnimatePresence>
        {state === 'review' && isReviewExpanded && subtask.agentOutput && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            className="overflow-hidden"
          >
            <div className="mx-2 mb-2 rounded-md px-3 py-2.5 text-[11px] leading-snug" style={{ backgroundColor: 'rgba(217, 119, 6, 0.06)' }}>
              <p className="line-clamp-4 whitespace-pre-line" style={{ color: '#1E293B' }}>{subtask.agentOutput}</p>
              <div className="flex items-center gap-3 mt-2.5">
                <button onClick={onAccept} className="text-[11px] font-semibold transition-colors hover:underline" style={{ color: '#10B981' }}>
                  Accept
                </button>
                <button
                  onClick={() => setShowReviseInput(true)}
                  className="text-[11px] font-medium transition-colors hover:underline"
                  style={{ color: '#94A3B8' }}
                >
                  Revise
                </button>
              </div>
              {showReviseInput && (
                <div className="mt-2 space-y-1.5">
                  <input
                    type="text"
                    value={reviseFeedback}
                    onChange={(e) => setReviseFeedback(e.target.value)}
                    placeholder="What should Kit change?"
                    className="w-full text-[11px] bg-background text-foreground rounded px-2 py-1.5 border border-border outline-none focus:ring-1 focus:ring-ring"
                    autoFocus
                  />
                  <div className="flex gap-1.5">
                    <Button size="sm" className="h-6 text-[10px] px-2" onClick={() => { onRevise(); setShowReviseInput(false); }}>
                      Send
                    </Button>
                    <Button size="sm" variant="ghost" className="h-6 text-[10px] px-2" onClick={() => setShowReviseInput(false)}>
                      Cancel
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
