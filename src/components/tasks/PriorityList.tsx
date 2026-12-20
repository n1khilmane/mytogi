import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { Task, AISuggestion } from '@/types/task';
import { SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { isActionable } from '@/lib/awaiting';
import { SortableTaskCard } from './SortableTaskCard';
import { TaskTreeItem } from './TaskTreeItem';
import { ReviewCommitmentCard } from './ReviewCommitmentCard';
import { EnrichmentCard, type EnrichmentGraduationData } from './EnrichmentCard';
import { AwaitingView } from '@/components/pending/AwaitingView';
import type { DraftCommitment } from '@/data/mockDrafts';
import { buildTaskTree, flattenTree, type TaskNode } from '@/lib/taskTree';
import { ChevronDown, ChevronRight, Eye, CornerDownRight } from 'lucide-react';
import { AnimatePresence, motion } from 'framer-motion';
import { cn } from '@/lib/utils';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Checkbox as UICheckbox } from '@/components/ui/checkbox';
import { AreaFilterBar } from '@/components/dashboard/AreaFilterBar';
import { getAreaColor } from '@/data/areas';
import { useMetaPrefs, MetaPrefsScopeContext, type MetaPrefKey } from '@/hooks/useMetaPrefs';

type DraftLayout = 'first' | 'mixed' | 'only';
type CommitmentSortMode = 'priority' | 'due-date';

// Convert AISuggestion to a minimal Task shape
function suggestionToTask(s: AISuggestion): Task {
  return {
    id: s.id,
    title: s.title,
    description: s.description,
    priority: s.suggestedPriority,
    status: s.suggestedStatus,
    estimatedMinutes: s.estimatedMinutes,
    dueDate: s.suggestedDueDate,
    createdAt: s.createdAt,
    source: s.source,
    sourceRef: s.sourceRef,
    sourceExcerpt: s.sourceExcerpt,
    subtasks: [],
    aiPlaced: true,
    aiPlacedAt: s.createdAt,
  };
}

type ViewMode = 'focus' | 'all';

const FOCUS_COUNT = 7;

type MergedItem =
  | { kind: 'task'; task: Task }
  | { kind: 'suggestion'; suggestion: AISuggestion; sIdx: number };

function buildMerged(tasks: Task[], _suggestions: AISuggestion[], _isInReviewMode: boolean, _activeReviewSuggestionId: string | null): MergedItem[] {
  // Only root tasks participate in the priority-sorted merged list.
  // Child tasks render via tree expansion under their parent.
  // The active triage suggestion is rendered separately at the top of the
  // list by ReviewCommitmentCard, so it does NOT enter the merged list —
  // including it here would render the same row twice.
  // Only ORDERED root tasks form the agenda. Unordered ones (agendaOrder == null)
  // live in the "to order" queue, not here. Sorted by manual agenda position asc
  // (replaces the old priority-desc sort now that AI scoring is off).
  const activeTasks = tasks.filter((t) => t.status !== 'completed' && t.status !== 'pending' && t.agendaOrder != null && !t.parentId);

  return activeTasks
    .map((task) => ({ kind: 'task' as const, task }))
    .sort((a, b) => (a.task.agendaOrder ?? Infinity) - (b.task.agendaOrder ?? Infinity));
}

function getItemId(item: MergedItem) {
  return item.kind === 'task' ? item.task.id : item.suggestion.id;
}

function getItemDueDate(item: MergedItem): Date | undefined {
  return item.kind === 'task' ? item.task.dueDate : item.suggestion.suggestedDueDate;
}

function getItemPriority(item: MergedItem): number {
  return item.kind === 'task' ? item.task.priority : item.suggestion.suggestedPriority;
}

function sortByDueDate(items: MergedItem[]): MergedItem[] {
  return [...items].sort((a, b) => {
    const dueA = getItemDueDate(a)?.getTime();
    const dueB = getItemDueDate(b)?.getTime();
    if (dueA !== undefined && dueB !== undefined) return dueA - dueB;
    if (dueA !== undefined) return -1;
    if (dueB !== undefined) return 1;
    return getItemPriority(b) - getItemPriority(a);
  });
}

// ── Due-date filter (driven by the "Today" stat cell) ───────────────────────
function matchesDueFilter(due: Date | undefined, filter: 'today' | 'due' | 'late'): boolean {
  if (!due) return false;
  const start = new Date();
  start.setHours(0, 0, 0, 0);
  const startMs = start.getTime();
  const endMs = startMs + 24 * 60 * 60 * 1000;
  const t = due.getTime();
  if (filter === 'due') return t >= startMs && t < endMs;   // due today only
  if (filter === 'late') return t < startMs;                // overdue only
  return t < endMs;                                          // 'today' = due today + overdue
}

// Display-only comparator for subtask (tree child) ordering — mirrors the
// root-level sort modes. Stable sort keeps childPosition order for ties, and
// stored childPosition is never mutated (DnD still persists manual order).
function compareTaskNodes(a: TaskNode, b: TaskNode, mode: CommitmentSortMode): number {
  if (mode === 'due-date') {
    const dueA = a.dueDate?.getTime();
    const dueB = b.dueDate?.getTime();
    if (dueA !== undefined && dueB !== undefined) return dueA - dueB;
    if (dueA !== undefined) return -1;
    if (dueB !== undefined) return 1;
  }
  return b.priority - a.priority;
}

function renderDropLine(key: string, depth: number, mode: 'reorder' | 'promote' = 'reorder') {
  const indentLeft = 10;
  const depthPx = depth * 28;
  const isPromote = mode === 'promote';
  const lineColor = isPromote ? 'rgb(245, 158, 11)' : 'rgb(124, 92, 252)';
  const glowColor = isPromote ? 'rgba(245, 158, 11, 0.18)' : 'rgba(124, 92, 252, 0.18)';
  const labelText = isPromote ? 'Un-nest here' : 'Move here';
  return (
    <motion.div
      key={key}
      initial={{ opacity: 0, scaleY: 0.3 }}
      animate={{ opacity: 1, scaleY: 1 }}
      exit={{ opacity: 0, scaleY: 0.3 }}
      transition={{ duration: 0.14, ease: [0.2, 0, 0, 1] }}
      style={{ position: 'relative', height: 6, margin: '2px 0', transformOrigin: 'center', pointerEvents: 'none' }}
    >
      <div style={{
        position: 'absolute',
        left: indentLeft + depthPx,
        right: 10,
        top: 1,
        height: 4,
        backgroundColor: lineColor,
        borderRadius: 2,
        boxShadow: `0 0 0 3px ${glowColor}`,
        transition: 'left 150ms ease-out',
      }} />
      <div style={{
        position: 'absolute',
        left: indentLeft + depthPx - 5,
        top: -3,
        width: 10,
        height: 10,
        borderRadius: '50%',
        backgroundColor: lineColor,
        boxShadow: `0 0 0 3px ${glowColor}`,
        transition: 'left 150ms ease-out',
      }} />
      <span style={{
        position: 'absolute',
        left: indentLeft + depthPx + 14,
        top: -7,
        fontSize: 9,
        fontWeight: 600,
        letterSpacing: 0.3,
        color: 'white',
        backgroundColor: lineColor,
        padding: '2px 7px',
        borderRadius: 10,
        whiteSpace: 'nowrap',
        transition: 'left 150ms ease-out',
        textTransform: 'uppercase',
      }}>
        {labelText}
      </span>
    </motion.div>
  );
}

interface PriorityListProps {
  tasks: Task[];
  suggestions: AISuggestion[];
  onTaskComplete: (id: string) => void;
  onTaskEdit: (task: Task) => void;
  onTaskUpdate?: (task: Task) => void;
  onTaskSnooze?: (task: Task) => void;
  onOpenFocusMode?: (task: Task) => void;
  onSuggestionAccept?: (suggestion: AISuggestion) => void;
  onSuggestionEdit?: (suggestion: AISuggestion) => void;
  onSuggestionDismiss?: (id: string) => void;
  onSuggestionReorder?: (suggestions: AISuggestion[]) => void;
  onClearAiPlaced?: (taskId: string) => void;
  focusedTaskId?: string | null;
  activeReviewSuggestionId?: string | null;
  isInReviewMode?: boolean;
  viewMode: ViewMode;
  onViewModeChange: (mode: ViewMode) => void;
  dashboardView?: 'focus' | 'pending';
  /** Due-date filter for the focus list ('today' = due + overdue). */
  dueDateFilter?: 'all' | 'today' | 'due' | 'late';
  /** Unfiltered tasks — used to resolve a matched subtask's parent title for the
   *  search-results breadcrumb (the parent may be filtered out of `tasks`). */
  allTasks?: Task[];
  /** True when a search query is active — renders the flat search-results view
   *  (subtasks included as standalone rows). */
  searchActive?: boolean;
  /** Preset filter forwarded to the Awaiting view. */
  awaitingInitialFilter?: 'all' | 'nudge' | 'late';
  /** Task id to auto-open in the Awaiting detail panel (deep-link). */
  awaitingInitialOpenId?: string | null;
  onBackToFocus?: () => void;
  onReactivatePending?: (task: Task) => void;
  onTaskDelete?: (id: string) => void;
  dropIndicator?: {
    overTaskId: string;
    position: 'above' | 'below';
    indent: boolean;
    promote?: boolean;
  } | null;
  activeDragId?: string | null;
  onFocusIdsChange?: (ids: string[]) => void;
  /** Bug 11: tasks the user explicitly pinned into Today's Focus by drag.
   *  These are kept in Focus regardless of natural priority order. */
  pinnedFocusIds?: string[];
  // ── Triage / Enrich (new commitments UI) ────────────────────────────────────
  activeTriageSuggestion?: AISuggestion | null;
  onTriageAccept?: (s: AISuggestion) => void;
  onTriageSnooze?: (id: string) => void;
  onTriageDismiss?: (id: string) => void;
  onTriageTitleChange?: (id: string, newTitle: string) => void;
  onExitReview?: () => void;
  activeEnrichDraft?: DraftCommitment | null;
  enrichQueue?: DraftCommitment[];
  activeEnrichIndex?: number;
  onEnrichComplete?: (id: string, data: EnrichmentGraduationData) => void;
  onEnrichSkip?: (id: string) => void;
  onEnrichDismiss?: (id: string) => void;
  onExitEnrich?: () => void;
}

export function PriorityList({
  tasks,
  suggestions,
  onTaskComplete,
  onTaskEdit,
  onTaskUpdate,
  onSuggestionAccept,
  onSuggestionDismiss,
  onSuggestionReorder,
  onClearAiPlaced,
  focusedTaskId,
  activeReviewSuggestionId,
  isInReviewMode = false,
  viewMode,
  dashboardView = 'focus',
  dueDateFilter = 'all',
  allTasks,
  searchActive = false,
  awaitingInitialFilter = 'all',
  awaitingInitialOpenId,
  onBackToFocus,
  onReactivatePending,
  onTaskDelete,
  dropIndicator,
  activeDragId,
  onFocusIdsChange,
  pinnedFocusIds,
  activeTriageSuggestion,
  onTriageAccept,
  onTriageSnooze,
  onTriageDismiss,
  onTriageTitleChange,
  onExitReview,
  activeEnrichDraft,
  enrichQueue,
  onEnrichComplete,
  onEnrichSkip,
  onEnrichDismiss,
  onExitEnrich,
}: PriorityListProps) {
  const [onDeckExpanded, setOnDeckExpanded] = useState(false);
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(new Set());
  const [draftLayout, setDraftLayout] = useState<DraftLayout>('first');
  const [focusSortMode, setFocusSortMode] = useState<CommitmentSortMode>('priority');
  const [allSortMode, setAllSortMode] = useState<CommitmentSortMode>('priority');

  // ── Areas filter + row-metadata visibility (eye popover) ─────────────────
  const [areasOpen, setAreasOpen] = useState(false);
  const [areaFilters, setAreaFilters] = useState<Set<string>>(new Set());
  const [metaPopoverOpen, setMetaPopoverOpen] = useState(false);
  const [metaPrefs, setMetaPref] = useMetaPrefs(viewMode);

  const renderSortLinks = (mode: CommitmentSortMode, onChange: (m: CommitmentSortMode) => void) => (
    <div className="ml-auto flex items-center gap-1.5 text-[11px]">
      {([
        ['priority', 'Priority'],
        ['due-date', 'Due date'],
      ] as const).map(([value, label], idx) => (
        <div key={value} className="flex items-center gap-1.5">
          {idx > 0 && <span className="text-muted-foreground/40">·</span>}
          <button
            onClick={() => onChange(value)}
            className={cn(
              'border-0 bg-transparent px-0 py-0.5 transition-colors',
              mode === value
                ? 'font-semibold text-foreground'
                : 'font-normal text-muted-foreground hover:text-foreground'
            )}
          >
            {label}
          </button>
        </div>
      ))}
      <span className="text-muted-foreground/40">·</span>
      <button
        onClick={() => setAreasOpen((v) => !v)}
        className={cn(
          'inline-flex items-center gap-1 border-0 bg-transparent px-0 py-0.5 transition-colors',
          areasOpen ? 'font-semibold text-foreground' : 'font-normal text-muted-foreground hover:text-foreground'
        )}
        aria-pressed={areasOpen}
      >
        Areas
        {!areasOpen && areaFilters.size > 0 && (
          <span
            className="inline-block rounded-full"
            style={{ width: 6, height: 6, background: getAreaColor(Array.from(areaFilters)[0]) }}
            title={`${areaFilters.size} area filter${areaFilters.size === 1 ? '' : 's'} applied`}
          />
        )}
      </button>
      <span className="text-muted-foreground/40 ml-1">·</span>
      <Popover open={metaPopoverOpen} onOpenChange={setMetaPopoverOpen}>
        <PopoverTrigger asChild>
          <button
            className="inline-flex items-center transition-colors ml-0.5 text-muted-foreground/60 hover:text-foreground"
            title="Row metadata"
            aria-label="Toggle row metadata visibility"
          >
            <Eye className="w-3.5 h-3.5" />
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="p-1.5 w-52">
          <div className="px-1.5 py-1 text-[10px] uppercase tracking-wide text-muted-foreground/70">
            Show on rows
          </div>
          {([
            ['areaIndicator', 'Area indicator'],
            ['dealValue', 'Deal value'],
            ['link', 'Linked item icon'],
            ['source', 'Source icon'],
            ['priority', 'Priority score'],
            ['notifications', 'Notifications'],
            ['dueDate', 'Due date'],
          ] as Array<[MetaPrefKey, string]>).map(([key, label]) => (
            <label
              key={key}
              className="flex items-center gap-2 px-1.5 py-1.5 rounded text-[12px] cursor-pointer hover:bg-muted/40"
            >
              <UICheckbox
                checked={metaPrefs[key]}
                onCheckedChange={(v) => setMetaPref(key, !!v)}
              />
              <span>{label}</span>
            </label>
          ))}
        </PopoverContent>
      </Popover>
    </div>
  );

  const renderAreaBar = () =>
    areasOpen ? (
      <div className="-mt-2 mb-3">
        <AreaFilterBar
          align="right"
          tasks={tasks}
          selected={areaFilters}
          onToggle={(area) =>
            setAreaFilters((prev) => {
              const next = new Set(prev);
              if (next.has(area)) next.delete(area);
              else next.add(area);
              return next;
            })
          }
          onClearAll={() => setAreaFilters(new Set())}
        />
      </div>
    ) : null;

  const handleToggleCollapse = useCallback((taskId: string) => {
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(taskId)) next.delete(taskId);
      else next.add(taskId);
      return next;
    });
  }, []);

  // ── Build tree from active tasks ──────────────────────────────────────────
  // Exclude UNORDERED roots (agendaOrder == null) — they live in the "to order"
  // queue, not the agenda. Subtasks (parentId != null) are always kept so nesting
  // renders under their ordered parent.
  const activeTasks = useMemo(
    () => tasks.filter((t) => t.status !== 'completed' && t.status !== 'pending' && (t.parentId != null || t.agendaOrder != null)),
    [tasks]
  );
  const treeRoots = useMemo(() => buildTaskTree(activeTasks), [activeTasks]);
  // Per-scope CONTIGUOUS display number. Roots ranked by agendaOrder; children
  // ranked by childPosition within their parent. Computed over the tree, which
  // already excludes completed tasks — so completing one shifts the rest up
  // (1,2,3 stays gap-free); undo (reopen) brings it back and renumbers.
  const numberByTaskId = useMemo(() => {
    const m = new Map<string, number>();
    [...treeRoots]
      .filter((n) => n.agendaOrder != null)
      .sort((a, b) => (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity))
      .forEach((n, i) => m.set(n.id, i + 1));
    const walk = (nodes: TaskNode[]) => {
      for (const n of nodes) {
        n.children.forEach((c, i) => m.set(c.id, i + 1));
        walk(n.children);
      }
    };
    walk(treeRoots);
    return m;
  }, [treeRoots]);
  const flatNodes = useMemo(() => flattenTree(treeRoots), [treeRoots]);
  const nodeMap = useMemo(() => {
    const m = new Map<string, TaskNode>();
    for (const { node } of flatNodes) m.set(node.id, node);
    return m;
  }, [flatNodes]);

  // Lookup for the search-results breadcrumb: a matched subtask's parent title. Uses the
  // unfiltered list so the parent resolves even when it was filtered out of `tasks`.
  const taskById = useMemo(() => {
    const m = new Map<string, Task>();
    for (const t of (allTasks ?? tasks)) m.set(t.id, t);
    return m;
  }, [allTasks, tasks]);

  // Visible flat nodes — exclude descendants of collapsed parents
  const visibleFlatNodes = useMemo(() => {
    return flatNodes.filter(({ node }) => {
      // Check if any ancestor is collapsed
      return !node.path.some((ancestorId) => collapsedIds.has(ancestorId));
    });
  }, [flatNodes, collapsedIds]);

  // ── Stable Focus cluster ────────────────────────────────────────────────────
  const mergedRaw = buildMerged(tasks, suggestions, isInReviewMode, activeReviewSuggestionId ?? null);
  const merged = useMemo(() => {
    let out = mergedRaw;
    if (areaFilters.size > 0) {
      out = out.filter((m) => {
        if (m.kind !== 'task') return true;
        return m.task.area ? areaFilters.has(m.task.area) : false;
      });
    }
    return out;
  }, [mergedRaw, areaFilters]);
  const mergedRef = useRef(merged);
  mergedRef.current = merged;

  const [focusIds, setFocusIds] = useState<string[]>(() =>
    merged.slice(0, FOCUS_COUNT).map(getItemId)
  );
  const [exitingIds, setExitingIds] = useState<Set<string>>(new Set());

  const prevFocusIdsRef = useRef(focusIds);
  useEffect(() => {
    prevFocusIdsRef.current = focusIds;
  }, [focusIds]);

  // Bug 6: when area filters change, recompute focusIds against the filtered
  // set. Otherwise stale IDs (no longer in `merged`) leave sortByDueDate's
  // findIndex returning -1, breaking the ordering.
  const areaFilterKey = Array.from(areaFilters).sort().join('|');
  const prevAreaFilterKeyRef = useRef(areaFilterKey);
  useEffect(() => {
    if (prevAreaFilterKeyRef.current === areaFilterKey) return;
    prevAreaFilterKeyRef.current = areaFilterKey;
    setFocusIds(mergedRef.current.slice(0, FOCUS_COUNT).map(getItemId));
  }, [areaFilterKey]);

  // Bug 11: ensure tasks pinned to Focus by the user are always present in
  // focusIds, regardless of natural priority order.
  useEffect(() => {
    if (!pinnedFocusIds || pinnedFocusIds.length === 0) return;
    const allIds = new Set(mergedRef.current.map(getItemId));
    setFocusIds((prev) => {
      const seen = new Set(prev);
      const additions = pinnedFocusIds.filter((id) => allIds.has(id) && !seen.has(id));
      if (additions.length === 0) return prev;
      return [...prev, ...additions];
    });
  }, [pinnedFocusIds, tasks]);

  // Track previous root task IDs to detect newly promoted tasks
  const prevRootIdsRef = useRef<Set<string>>(new Set(merged.map(getItemId)));

  useEffect(() => {
    const current = prevFocusIdsRef.current;
    const allIds = mergedRef.current.map(getItemId);
    const existingSet = new Set(current);

    // Detect newly promoted tasks (root tasks that weren't in the previous merged list)
    const currentRootIds = new Set(allIds);
    const newRootIds = allIds.filter((id) => !prevRootIdsRef.current.has(id));
    prevRootIdsRef.current = currentRootIds;

    // If there are newly promoted tasks, insert them into focusIds at their priority position
    if (newRootIds.length > 0) {
      setFocusIds((prev) => {
        const live = prev.filter((id) => allIds.includes(id));
        // Insert new tasks at their position in the merged priority order
        const result = [...live];
        for (const newId of newRootIds) {
          if (!result.includes(newId)) {
            // Find where to insert based on merged order
            const mergedIdx = allIds.indexOf(newId);
            let insertAt = result.length;
            for (let i = 0; i < result.length; i++) {
              const existingIdx = allIds.indexOf(result[i]);
              if (mergedIdx < existingIdx) {
                insertAt = i;
                break;
              }
            }
            result.splice(insertAt, 0, newId);
          }
        }
        // Cap at FOCUS_COUNT
        return result.slice(0, FOCUS_COUNT);
      });
      return;
    }

    // Normal backfill: fill gaps when tasks are completed/removed
    const available = allIds.filter((id) => !existingSet.has(id));
    const gap = FOCUS_COUNT - current.filter((id) => allIds.includes(id)).length;
    if (gap > 0 && available.length > 0) {
      setFocusIds((prev) => {
        const live = prev.filter((id) => allIds.includes(id));
        const fill = available.slice(0, FOCUS_COUNT - live.length);
        return [...live, ...fill];
      });
    }
  }, [tasks, suggestions]);

  // Suggestions no longer enter the merged list (rendered separately by
  // ReviewCommitmentCard above). Strip any stale suggestion IDs from focusIds
  // so we don't keep phantom slots that have nothing to render.
  useEffect(() => {
    const suggestionIdSet = new Set(suggestions.map((s) => s.id));
    setFocusIds((prev) => {
      const cleaned = prev.filter((id) => !suggestionIdSet.has(id));
      return cleaned.length === prev.length ? prev : cleaned;
    });
  }, [suggestions]);

  const itemMap = new Map<string, MergedItem>(
    merged.map((m) => [getItemId(m), m])
  );

  const focusIdSet = new Set(focusIds);
  // Include visible tree node IDs (exclude collapsed children) plus suggestion IDs
  const visibleNodeIds = visibleFlatNodes.map(({ node }) => node.id);
  const onDeckIds = merged.map(getItemId).filter((id) => !focusIdSet.has(id));
  const allIds = [...new Set([...focusIds, ...onDeckIds, ...visibleNodeIds])];

  const handleFocusComplete = useCallback((taskId: string) => {
    setExitingIds((s) => new Set(s).add(taskId));

    setTimeout(() => {
      onTaskComplete(taskId);

      const currentMerged = mergedRef.current;
      const currentFocusSet = new Set(prevFocusIdsRef.current.filter((id) => id !== taskId));
      const nextItem = currentMerged.find((m) => !currentFocusSet.has(getItemId(m)));
      const nextId = nextItem ? getItemId(nextItem) : null;

      setExitingIds((s) => { const n = new Set(s); n.delete(taskId); return n; });

      setFocusIds((prev) => {
        const without = prev.filter((id) => id !== taskId);
        if (nextId) return [...without, nextId];
        return without;
      });
    }, 300);
  }, [onTaskComplete]);

  const sortedSuggestions = [...suggestions].sort((a, b) => b.suggestedPriority - a.suggestedPriority);

  const renderItem = (id: string, opts: { onComplete?: (id: string) => void; focusRank?: number; sortMode?: CommitmentSortMode } = {}) => {
    const entry = itemMap.get(id);
    if (!entry) return null;

    if (entry.kind === 'suggestion') {
      const { suggestion, sIdx } = entry;
      const ghostTask = suggestionToTask(suggestion);
      const isActiveReview = activeReviewSuggestionId === suggestion.id;

      if (isActiveReview) {
        return (
          <motion.div
            key={suggestion.id}
            initial={{ opacity: 0.98, y: 2 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.16, ease: 'easeOut' }}
          >
            <SortableTaskCard
              task={ghostTask}
              onComplete={() => {}}
              onEdit={() => {}}
              ghostMode
              ghostSuggestion={suggestion}
              onGhostAccept={(s) => onSuggestionAccept?.(s)}
              onGhostDismiss={(id) => onSuggestionDismiss?.(id)}
              onGhostMoveUp={() => {
                const newOrder = [...sortedSuggestions];
                if (sIdx > 0) {
                  [newOrder[sIdx - 1], newOrder[sIdx]] = [newOrder[sIdx], newOrder[sIdx - 1]];
                  onSuggestionReorder?.(newOrder);
                }
              }}
              onGhostMoveDown={() => {
                const newOrder = [...sortedSuggestions];
                if (sIdx < newOrder.length - 1) {
                  [newOrder[sIdx], newOrder[sIdx + 1]] = [newOrder[sIdx + 1], newOrder[sIdx]];
                  onSuggestionReorder?.(newOrder);
                }
              }}
              isGhostFirst={sIdx === 0}
              isGhostLast={sIdx === sortedSuggestions.length - 1}
            />
          </motion.div>
        );
      }

      return null;
    }

    const { task } = entry;
    const treeNode = nodeMap.get(task.id);

    // Render a single tree node (root or child)
    const renderTreeNode = (node: TaskNode) => (
      <div
        key={node.id}
        style={isInReviewMode ? { transition: 'opacity 300ms ease, filter 300ms ease' } : undefined}
      >
        <TaskTreeItem
          node={node}
          onComplete={opts.onComplete ?? onTaskComplete}
          onEdit={onTaskEdit}
          onUpdate={onTaskUpdate}
          isCollapsed={collapsedIds.has(node.id)}
          onToggleCollapse={handleToggleCollapse}
          displayNumber={numberByTaskId.get(node.id)}
          isFocused={focusedTaskId === node.id}
          onClearAiPlaced={node.aiPlaced ? () => onClearAiPlaced?.(node.id) : undefined}
          isInReviewMode={isInReviewMode}
          focusRank={node.depth === 0 ? opts.focusRank : undefined}
          isNestTarget={!!(dropIndicator?.indent && dropIndicator?.overTaskId === node.id)}
        />
      </div>
    );

    // Collect visible descendants (not collapsed) with animation wrapper.
    // Skip descendants of the actively-dragged parent so its subtree visually
    // collapses into the drag overlay (the +N pill conveys the count).
    const collectVisible = (node: TaskNode): React.ReactNode[] => {
      if (node.children.length === 0) return [];
      if (activeDragId && (node.id === activeDragId || node.path.includes(activeDragId))) return [];
      const elements: React.ReactNode[] = [];
      if (!collapsedIds.has(node.id)) {
        // Display-only subtask sort matching the active root sort mode.
        const orderedChildren = opts.sortMode
          ? [...node.children].sort((a, b) => compareTaskNodes(a, b, opts.sortMode!))
          : node.children;
        for (const child of orderedChildren) {
          if (activeDragId && child.path.includes(activeDragId)) continue;
          elements.push(
            <motion.div
              key={`child-${child.id}`}
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.2, ease: [0.25, 1, 0.5, 1] }}
              style={{ overflow: 'hidden' }}
            >
              {renderTreeNode(child)}
            </motion.div>
          );
          elements.push(...collectVisible(child));
        }
      }
      return elements;
    };

    if (treeNode) {
      return (
        <>
          {renderTreeNode(treeNode)}
          <AnimatePresence>
            {!collapsedIds.has(treeNode.id) && collectVisible(treeNode)}
          </AnimatePresence>
        </>
      );
    }

    return (
      <div
        key={task.id}
        style={isInReviewMode ? { transition: 'opacity 300ms ease, filter 300ms ease' } : undefined}
      >
        <SortableTaskCard
          task={task}
          onComplete={opts.onComplete ?? onTaskComplete}
          onEdit={onTaskEdit}
          onUpdate={onTaskUpdate}
          displayNumber={numberByTaskId.get(task.id)}
          isFocused={focusedTaskId === task.id}
          onClearAiPlaced={task.aiPlaced ? () => onClearAiPlaced?.(task.id) : undefined}
          isInReviewMode={isInReviewMode}
          focusRank={opts.focusRank}
          isNestTarget={dropIndicator?.indent && dropIndicator?.overTaskId === task.id}
        />
      </div>
    );
  };

  const renderFocusItem = (id: string, focusIndex: number) => {
    const isExiting = exitingIds.has(id);
    const entry = itemMap.get(id);

    if (!entry && !isExiting) return null;

    if (isExiting) {
      return (
        <motion.div
          key={`${id}-exiting`}
          initial={{ opacity: 1, height: 'auto', scaleY: 1 }}
          animate={{ opacity: 0, height: 0, scaleY: 0.96 }}
          transition={{ duration: 0.28, ease: [0.4, 0, 0.2, 1] }}
          style={{ overflow: 'hidden', transformOrigin: 'top' }}
        />
      );
    }

    return (
      <div key={id}>
        {renderItem(id, { onComplete: handleFocusComplete, focusRank: focusIndex + 1, sortMode: focusSortMode })}
      </div>
    );
  };

  // Flat standalone row for the search / due-date filtered views — renders a task
  // (root OR child subtask) as its own card, with a breadcrumb to its parent when it's a
  // subtask. Does NOT expand the subtree (each match is its own row).
  const renderFlatRow = (task: Task): React.ReactNode => {
    const parentTitle = task.parentId ? taskById.get(task.parentId)?.title : undefined;
    return (
      <div style={isInReviewMode ? { transition: 'opacity 300ms ease, filter 300ms ease' } : undefined}>
        {parentTitle && (
          <div className="flex items-center gap-1 pl-1 mb-0.5 text-[11px] text-muted-foreground">
            <CornerDownRight className="h-3 w-3 shrink-0" />
            <span className="truncate">under {parentTitle}</span>
          </div>
        )}
        <SortableTaskCard
          task={task}
          onComplete={onTaskComplete}
          onEdit={onTaskEdit}
          onUpdate={onTaskUpdate}
          displayNumber={numberByTaskId.get(task.id)}
          isFocused={focusedTaskId === task.id}
          onClearAiPlaced={task.aiPlaced ? () => onClearAiPlaced?.(task.id) : undefined}
          isInReviewMode={isInReviewMode}
        />
      </div>
    );
  };

  const showFocusView = viewMode === 'focus';

  // ── Pending view — redesigned awaiting commitments (rows + detail sidebar) ──
  if (dashboardView === 'pending') {
    return (
      <AwaitingView
        tasks={tasks}
        onBackToFocus={onBackToFocus}
        onReactivatePending={onReactivatePending}
        onTaskUpdate={onTaskUpdate}
        onTaskComplete={onTaskComplete}
        onTaskEdit={onTaskEdit}
        onTaskDelete={onTaskDelete}
        initialFilter={awaitingInitialFilter}
        initialOpenAwaitingId={awaitingInitialOpenId}
      />
    );
  }

  // ── Flat filtered view: search results OR the "Today"/"Late" due-date filter ──
  // Both flatten the tree so a matching SUBTASK (child Task) shows as its OWN row (with a
  // breadcrumb to its parent) instead of being hidden — the default tree view renders
  // root tasks only and reveals children only under a rendered parent. Search matches are
  // pre-filtered upstream (Index `filteredTasks`); the due filter is applied here over the
  // full active set (roots + children), matching the "N today / N late" badge counts.
  if (searchActive || dueDateFilter !== 'all') {
    const dueMode = dueDateFilter !== 'all';
    // The due filter runs over the SAME set the strip counts (isActionable) — which
    // includes roots still in the "to order" queue — so "2 late" never opens an empty
    // list. activeTasks excludes those roots because the agenda tree must not show them.
    let rows = dueMode ? tasks.filter(isActionable) : activeTasks;
    if (dueMode) rows = rows.filter((t) => matchesDueFilter(t.dueDate, dueDateFilter));
    const ordered = [...rows].sort((a, b) => {
      if (dueMode) {
        const da = a.dueDate?.getTime();
        const db = b.dueDate?.getTime();
        if (da !== undefined && db !== undefined) return da - db;
        if (da !== undefined) return -1;
        if (db !== undefined) return 1;
      }
      return (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity);
    });
    const label =
      dueDateFilter === 'today' ? 'Due today + overdue'
        : dueDateFilter === 'due' ? 'Due today'
          : dueDateFilter === 'late' ? 'Overdue'
            : 'Search results';
    return (
      <MetaPrefsScopeContext.Provider value={viewMode}>
        <SortableContext items={ordered.map((t) => t.id)} strategy={verticalListSortingStrategy}>
          <div className="space-y-0">
            <div className="flex items-baseline gap-3 mb-4">
              <span style={{ fontSize: 13, fontWeight: 600, color: '#4b5563' }}>{label}</span>
              <span style={{ fontSize: 12, color: '#9ca3af' }}>Showing {ordered.length}</span>
            </div>
            {ordered.length === 0 ? (
              <div className="flex flex-col items-center justify-center py-16 text-center">
                <p className="text-[13px] font-medium text-foreground/70">Nothing here</p>
                <p className="text-[11px] text-muted-foreground mt-1">
                  {dueMode ? 'No commitments match this filter.' : 'No tasks or subtasks match your search.'}
                </p>
              </div>
            ) : (
              <div className="space-y-1.5">
                {ordered.map((t) => (
                  <div key={t.id}>{renderFlatRow(t)}</div>
                ))}
              </div>
            )}
          </div>
        </SortableContext>
      </MetaPrefsScopeContext.Provider>
    );
  }

  // ── Focus / All view (default) ──────────────────────────────────────────────
  return (
    <MetaPrefsScopeContext.Provider value={viewMode}>
    <SortableContext items={allIds} strategy={verticalListSortingStrategy}>
      <div className="space-y-0">
        {/* Triage card (Review tab) */}
        {activeTriageSuggestion && (
          <div className="mb-2">
            <ReviewCommitmentCard
              suggestion={activeTriageSuggestion}
              onAccept={onTriageAccept ?? (() => {})}
              onSnooze={onTriageSnooze ?? (() => {})}
              onDismiss={onTriageDismiss ?? (() => {})}
              onTitleChange={onTriageTitleChange}
              onExitReview={onExitReview ?? (() => {})}
            />
          </div>
        )}

        {/* Enrich card (Drafts tab) */}
        {activeEnrichDraft && (
          <>
            <div className="mb-2">
              <EnrichmentCard
                key={activeEnrichDraft.id}
                draft={activeEnrichDraft}
                onComplete={onEnrichComplete ?? (() => {})}
                onSkip={onEnrichSkip ?? (() => {})}
                onDismiss={onEnrichDismiss ?? (() => {})}
                onExitEnrich={onExitEnrich ?? (() => {})}
                isActive
              />
            </div>
            {/* Draft layout pills */}
            {(enrichQueue?.length ?? 0) > 0 && (
              <div className="flex items-center gap-1 mb-3 ml-1 text-[12px]">
                <span className="text-muted-foreground/70 mr-1">Drafts:</span>
                {([
                  { key: 'only' as const, label: 'Isolated' },
                  { key: 'first' as const, label: 'Pinned top' },
                  { key: 'mixed' as const, label: 'By priority' },
                ]).map((opt) => (
                  <button
                    key={opt.key}
                    onClick={() => setDraftLayout(opt.key)}
                    className={cn(
                      'px-2 py-0.5 rounded transition-colors',
                      draftLayout === opt.key
                        ? 'bg-muted text-foreground shadow-sm font-medium'
                        : 'text-muted-foreground hover:text-foreground'
                    )}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            )}
          </>
        )}

        {showFocusView ? (
          <>
            {/* Today's Focus label */}
            <div className="flex items-baseline gap-3 mb-4">
              <span style={{ fontSize: 13, fontWeight: 600, color: '#4b5563' }}>
                Today's Focus
              </span>
              <span style={{ fontSize: 12, color: '#9ca3af' }}>
                Showing {Math.min(focusIds.length, merged.length)}
              </span>
              {renderSortLinks(focusSortMode, setFocusSortMode)}
            </div>

            {renderAreaBar()}

            {/* Focus items */}
            <div className="space-y-1.5">
              {(() => {
                // Apply the active sort mode to the merged list, then index focusIds by it
                const orderedMerged = focusSortMode === 'due-date' ? sortByDueDate(merged) : merged;
                const sortedFocusIds = [...focusIds].sort((a, b) => {
                  const aIdx = orderedMerged.findIndex(m => getItemId(m) === a);
                  const bIdx = orderedMerged.findIndex(m => getItemId(m) === b);
                  return aIdx - bIdx;
                });
                // Report sorted IDs up to Dashboard for priority interpolation
                onFocusIdsChange?.(sortedFocusIds);

                return (
                  <AnimatePresence initial={false}>
                    {sortedFocusIds.flatMap((id, idx) => {
                      const elements: React.ReactNode[] = [];
                      const overDepth = nodeMap.get(id)?.depth ?? 0;
                      const activeDepth = activeDragId ? (nodeMap.get(activeDragId)?.depth ?? 0) : 0;
                      const lineDepth = dropIndicator?.promote ? Math.max(0, activeDepth - 1) : overDepth;
                      const lineMode: 'reorder' | 'promote' = dropIndicator?.promote ? 'promote' : 'reorder';
                      const showLine = !!dropIndicator && !dropIndicator.indent && dropIndicator.overTaskId === id && activeDragId !== id;
                      if (showLine && dropIndicator!.position === 'above') {
                        elements.push(renderDropLine(`drop-above-${id}`, lineDepth, lineMode));
                      }
                      elements.push(renderFocusItem(id, idx));
                      if (showLine && dropIndicator!.position === 'below') {
                        elements.push(renderDropLine(`drop-below-${id}`, lineDepth, lineMode));
                      }
                      return elements;
                    })}
                  </AnimatePresence>
                );
              })()}
            </div>

            {/* On Deck */}
            {onDeckIds.length > 0 && (
              <div style={{ marginTop: 28 }}>
                <button
                  onClick={() => setOnDeckExpanded((v) => !v)}
                  className="flex items-center gap-1.5 group transition-colors"
                  style={{ marginBottom: onDeckExpanded ? 14 : 0 }}
                >
                  <span style={{ fontSize: 12, fontWeight: 500, letterSpacing: '0.03em', color: '#9ca3af' }} className="group-hover:text-foreground transition-colors">
                    On Deck ({onDeckIds.length})
                  </span>
                  {onDeckExpanded
                    ? <ChevronDown className="w-3 h-3" style={{ color: '#9ca3af' }} />
                    : <ChevronRight className="w-3 h-3" style={{ color: '#9ca3af' }} />}
                </button>

                <AnimatePresence>
                  {onDeckExpanded && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: 'auto' }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.22, ease: 'easeOut' }}
                      className="overflow-hidden"
                    >
                      <div className="space-y-1.5">
                        {onDeckIds.map((id) => {
                          const item = renderItem(id, { sortMode: focusSortMode });
                          return item ? <div key={id}>{item}</div> : null;
                        })}
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            )}
          </>
        ) : (
          /* All view */
          <div>
            <div className="flex items-baseline gap-3 mb-4">
              <span style={{ fontSize: 13, fontWeight: 600, color: '#4b5563' }}>All Commitments</span>
              <span style={{ fontSize: 12, color: '#9ca3af' }}>Showing {merged.length}</span>
              {renderSortLinks(allSortMode, setAllSortMode)}
            </div>
            {renderAreaBar()}
            <div className="space-y-1.5">
            <AnimatePresence initial={false}>
              {(allSortMode === 'due-date' ? sortByDueDate(merged) : merged).flatMap((entry) => {
                const id = getItemId(entry);
                const item = renderItem(id, { sortMode: allSortMode });
                if (!item) return [];
                const elements: React.ReactNode[] = [];
                const overDepth = nodeMap.get(id)?.depth ?? 0;
                const activeDepth = activeDragId ? (nodeMap.get(activeDragId)?.depth ?? 0) : 0;
                const lineDepth = dropIndicator?.promote ? Math.max(0, activeDepth - 1) : overDepth;
                const lineMode: 'reorder' | 'promote' = dropIndicator?.promote ? 'promote' : 'reorder';
                const showLine = !!dropIndicator && !dropIndicator.indent && dropIndicator.overTaskId === id && activeDragId !== id;
                if (showLine && dropIndicator!.position === 'above') {
                  elements.push(renderDropLine(`drop-above-${id}`, lineDepth, lineMode));
                }
                elements.push(<div key={id}>{item}</div>);
                if (showLine && dropIndicator!.position === 'below') {
                  elements.push(renderDropLine(`drop-below-${id}`, lineDepth, lineMode));
                }
                return elements;
              })}
            </AnimatePresence>
            </div>
          </div>
        )}
      </div>
    </SortableContext>
    </MetaPrefsScopeContext.Provider>
  );
}
