import { Task, AISuggestion, TaskStatus } from '@/types/task';
import { getPriorityColor } from '@/lib/priorityColor';
import {
  useNestTask, useAcceptCommitment, useDismissCommitment,
  useDrafts, useGraduateDraft, useDismissDraft, useSnoozeDraft, useSnoozeCommitment,
  useUpdateCommitment, useReorderAgenda, useSetAgendaPosition,
} from '@/hooks/useApi';
import { wouldCreateCycle, getMaxDepthAfterNest, getDescendantIds } from '@/lib/taskTree';
import type { AcceptCommitmentPayload, DismissCommitmentPayload } from '@/lib/api';
import { DismissReasonDialog } from '@/components/suggestions/DismissReasonDialog';
import { SuggestionEditPanel } from '@/components/suggestions/SuggestionEditPanel';
import { PriorityList } from '@/components/tasks/PriorityList';
import { ToOrderLane } from '@/components/tasks/ToOrderLane';
import { ScheduleSidebar } from '@/components/calendar/ScheduleSidebar';
import { TaskDetailPanel } from '@/components/tasks/TaskDetailPanel';
import { ExecutionIntelligenceStrip, type TriageMode } from './ExecutionIntelligenceStrip';
import type { EnrichmentGraduationData } from '@/components/tasks/EnrichmentCard';
import { cn } from '@/lib/utils';
import {
  GripVertical,
  X,
  Filter,
  CalendarDays,
  Sparkles,
} from 'lucide-react';

import {
  DndContext,
  DragEndEvent,
  DragOverlay,
  DragStartEvent,
  DragOverEvent,
  DragMoveEvent,
  closestCenter,
  pointerWithin,
  CollisionDetection,
  PointerSensor,
  TouchSensor,
  KeyboardSensor,
  useSensor,
  useSensors,
} from '@dnd-kit/core';
import {
  arrayMove,
  sortableKeyboardCoordinates,
} from '@dnd-kit/sortable';
import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import { toast } from 'sonner';
import { motion, AnimatePresence } from 'framer-motion';
import type { ReviewBannerState } from '@/components/tasks/ReviewBanner';

import type { StatCardId } from '@/components/layout/Header';



import { MyCommitments } from '@/components/v4/MyCommitments';
import { WaitingOnOthers } from '@/components/v4/WaitingOnOthers';
import { getUiV4Enabled } from '@/components/v4/rules';

interface DashboardProps {
  /** UI v4 page (sidebar: My commitments / Waiting on others). Ignored when the v4 flag is off. */
  v4Page?: 'mine' | 'woo';
  tasks: Task[];
  /** Unfiltered task list — used for search-result breadcrumb parent lookup when a
   *  matched subtask's parent has been filtered out of `tasks`. */
  allTasks?: Task[];
  /** True when a search query is active — drives the flat search-results view. */
  searchActive?: boolean;
  suggestions: AISuggestion[];
  onTaskComplete: (id: string) => void;
  onTaskEdit: (task: Task, opts?: { blank?: boolean }) => void;
  onTaskUpdate?: (task: Task) => void;
  onTaskSnooze?: (task: Task) => void;
  onOpenFocusMode?: (task: Task) => void;
  onTaskReorder?: (tasks: Task[]) => void;
  onReorderTaskToPosition?: (taskId: string, targetPosition: number, status: TaskStatus) => void;
  onAddTask?: (title: string, status: TaskStatus) => void;
  onQuickAddCommitment?: (title: string) => void;
  onSuggestionAccept: (suggestion: AISuggestion) => void;
  onSuggestionEdit: (suggestion: AISuggestion) => void;
  onSuggestionDismiss: (id: string) => void;
  onSuggestionReorder: (suggestions: AISuggestion[]) => void;
  onSuggestionDropToSection: (suggestion: AISuggestion, status: TaskStatus) => void;
  focusedTaskId?: string | null;
  onNavigateToCalendar?: () => void;
  statsOrder: StatCardId[];
  onRemoveStat?: (id: StatCardId) => void;
  onClearAiPlaced?: (taskId: string) => void;
  detailPanelTask?: Task | null;
  onDetailPanelClose?: () => void;
  onDetailPanelUpdate?: (task: Task) => void;
  onDetailPanelOpenTask?: (task: Task) => void;
  onDetailPanelComplete?: (id: string) => void;
  onDetailPanelDelete?: (id: string) => void;
  onDismissUnscored?: (taskId: string) => void;
  /** Deep-link: a pending task id to open in the Awaiting view (extension ?task=). */
  initialAwaitingTaskId?: string | null;
}

export function Dashboard({
  v4Page = 'mine',
  tasks,
  allTasks,
  searchActive,
  suggestions,
  onTaskComplete,
  onTaskEdit,
  onTaskUpdate,
  onSuggestionAccept,
  onSuggestionDismiss,
  onSuggestionReorder,
  onSuggestionDropToSection,
  focusedTaskId,
  onRemoveStat,
  onClearAiPlaced,
  detailPanelTask,
  onDetailPanelClose,
  onDetailPanelUpdate,
  onDetailPanelOpenTask,
  onDetailPanelComplete,
  onDetailPanelDelete,
  onDismissUnscored,
  initialAwaitingTaskId,
}: DashboardProps) {
  const nestTaskMutation = useNestTask();
  const reorderAgendaMutation = useReorderAgenda();
  const setAgendaPositionMutation = useSetAgendaPosition();
  const acceptCommitmentMutation = useAcceptCommitment();
  const dismissCommitmentMutation = useDismissCommitment();
  const snoozeCommitmentMutation = useSnoozeCommitment();
  const draftsQuery = useDrafts();
  const graduateDraftMutation = useGraduateDraft();
  const dismissDraftMutation = useDismissDraft();
  const snoozeDraftMutation = useSnoozeDraft();

  const [reviewDismissModal, setReviewDismissModal] = useState<{ suggestion: AISuggestion | null }>({ suggestion: null });
  const [reviewEditModal, setReviewEditModal] = useState<{ suggestion: AISuggestion | null }>({ suggestion: null });
  const [activeDragId, setActiveDragId] = useState<string | null>(null);
  const [, setIsDraggingTask] = useState(false);
  const [, setIsDraggingStat] = useState(false);
  const [activeFilter, setActiveFilter] = useState<string | null>(null);
  // View state: 'focus' shows the normal priority list, 'pending' shows pending commitments
  const [dashboardView, setDashboardView] = useState<'focus' | 'pending'>('focus');
  const uiV4 = useMemo(() => getUiV4Enabled(), []);
  // Due-date filter on the focus list, driven by the "Today" stat cell ('today' = due + late).
  const [dueDateFilter, setDueDateFilter] = useState<'all' | 'today' | 'due' | 'late'>('all');
  // Preset filter applied to the Awaiting view when opened from the "awaiting" stat sub-counts.
  const [awaitingInitialFilter, setAwaitingInitialFilter] = useState<'all' | 'nudge' | 'late'>('all');

  // Deep-link: when the extension opens a pending task, switch to the Awaiting view.
  useEffect(() => {
    if (initialAwaitingTaskId) setDashboardView('pending');
  }, [initialAwaitingTaskId]);
  
  const [showSchedule, setShowSchedule] = useState(false);
  const [listViewMode, setListViewMode] = useState<'focus' | 'all'>('focus');

  // ── Drag-to-nest/reorder state ──────────────────────────────────────────────
  const [dropIndicator, setDropIndicator] = useState<{
    overTaskId: string;
    position: 'above' | 'below';
    indent: boolean; // true = nest as child task
    promote: boolean; // true = un-nest (promote to root)
  } | null>(null);
  const dragCursorX = useRef<number>(0);
  const focusListRef = useRef<string[]>([]);  // sorted focus IDs from PriorityList

  // Bug 11: tasks the user has manually pinned into Today's Focus by dragging
  // them up from On Deck. Persisted in localStorage so the pin survives reloads.
  const [pinnedFocusIds, setPinnedFocusIds] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem('togi-pinned-focus-ids');
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });
  useEffect(() => {
    try {
      localStorage.setItem('togi-pinned-focus-ids', JSON.stringify(pinnedFocusIds));
    } catch { /* ignore quota / private mode */ }
  }, [pinnedFocusIds]);
  const pinTaskToFocus = useCallback((taskId: string) => {
    setPinnedFocusIds((prev) => (prev.includes(taskId) ? prev : [...prev, taskId]));
  }, []);
  // Auto-clean: drop pins for tasks that no longer exist or are completed.
  useEffect(() => {
    setPinnedFocusIds((prev) => {
      const live = new Set(tasks.filter((t) => t.status !== 'completed').map((t) => t.id));
      const cleaned = prev.filter((id) => live.has(id));
      return cleaned.length === prev.length ? prev : cleaned;
    });
  }, [tasks]);
  const [stripCollapsed, setStripCollapsed] = useState(false);
  const [triageMode, setTriageMode] = useState<TriageMode>('idle');
  const enrichQueue = useMemo(() => {
    const drafts = draftsQuery.data ?? [];
    return [...drafts].sort((a, b) => a.addedAt.getTime() - b.addedAt.getTime());
  }, [draftsQuery.data]);
  const [activeEnrichIndex, setActiveEnrichIndex] = useState(0);

  // Memoized together (rollout 05 P4): these ran on every Dashboard render,
  // right next to derivations that were already memoized.
  const { unscoredTasks, unscoredAgingCount, unorderedTasks, orderedCount } = useMemo(() => {
    const unscored = tasks.filter((t) => t.unscored);
    return {
      unscoredTasks: unscored,
      unscoredAgingCount: unscored.filter(
        (t) => (Date.now() - t.createdAt.getTime()) > 3 * 24 * 60 * 60 * 1000
      ).length,
      // "To order" queue: active root tasks with no agenda position yet.
      unorderedTasks: tasks.filter(
        (t) => t.status !== 'completed' && t.status !== 'pending' && t.agendaOrder == null && !t.parentId
      ),
      orderedCount: tasks.filter(
        (t) => t.status !== 'completed' && t.status !== 'pending' && t.agendaOrder != null && !t.parentId
      ).length,
    };
  }, [tasks]);

  // Contiguous rank of the detail-panel task — same per-scope numbering the list
  // cards use (roots by agendaOrder, children by childPosition, over non-completed
  // tasks), so the panel # matches the board instead of a stale raw agendaOrder.
  const detailPanelDisplayNumber = useMemo(() => {
    const t = detailPanelTask;
    if (!t) return undefined;
    if (t.parentId == null) {
      const roots = tasks
        .filter((x) => x.status !== 'completed' && x.status !== 'pending' && x.parentId == null && x.agendaOrder != null)
        .sort((a, b) => (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity));
      const idx = roots.findIndex((x) => x.id === t.id);
      return idx >= 0 ? idx + 1 : undefined;
    }
    const sibs = tasks
      .filter((x) => x.status !== 'completed' && x.status !== 'pending' && x.parentId === t.parentId)
      .sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0));
    const idx = sibs.findIndex((x) => x.id === t.id);
    return idx >= 0 ? idx + 1 : undefined;
  }, [detailPanelTask, tasks]);

  // ── Sequential review flow ─────────────────────────────────────────────────
  // Cluster suggestions from the same source email so the user reviews
  // related items together. Within a cluster, sort by priority desc; between
  // clusters, order by the cluster's max priority desc.
  const reviewQueue = useMemo(() => {
    const buckets = new Map<string, AISuggestion[]>();
    for (const s of suggestions) {
      const key = s.sourceId ?? `__solo:${s.id}`;
      let bucket = buckets.get(key);
      if (!bucket) {
        bucket = [];
        buckets.set(key, bucket);
      }
      bucket.push(s);
    }
    for (const bucket of buckets.values()) {
      bucket.sort((a, b) => b.suggestedPriority - a.suggestedPriority);
    }
    return [...buckets.values()]
      .sort((a, b) => b[0].suggestedPriority - a[0].suggestedPriority)
      .flat();
  }, [suggestions]);
  const [bannerState, setBannerState] = useState<ReviewBannerState>(
    (suggestions.length > 0 || unscoredTasks.length > 0) ? 'idle' : 'complete'
  );
  const [reviewedCount, setReviewedCount] = useState(0);
  const [activeReviewIndex, setActiveReviewIndex] = useState(0);
  const [transitioning, setTransitioning] = useState(false);
  const prevSuggestionsLength = useRef(suggestions.length);

  useEffect(() => {
    if (suggestions.length > prevSuggestionsLength.current && bannerState === 'complete') {
      setBannerState('idle');
      setReviewedCount(0);
      setActiveReviewIndex(0);
    }
    prevSuggestionsLength.current = suggestions.length;
  }, [suggestions.length, bannerState]);

  const activeReviewSuggestionId =
    triageMode === 'reviewing' && reviewQueue[activeReviewIndex]
      ? reviewQueue[activeReviewIndex].id
      : null;

  const handleStartReview = useCallback(() => {
    setDashboardView('focus');
    setBannerState('reviewing');
    setTriageMode('reviewing');
    setActiveReviewIndex(0);
    setReviewedCount(0);
    setListViewMode('all');
  }, []);

  const handleExitReview = useCallback(() => {
    setBannerState('idle');
    setTriageMode('idle');
    setActiveReviewIndex(0);
  }, []);

  const handleStartEnrich = useCallback(() => {
    setDashboardView('focus');
    setTriageMode('enriching');
    setBannerState('idle');
    setActiveEnrichIndex(0);
    setListViewMode('all');
  }, []);

  const handleExitEnrich = useCallback(() => {
    setTriageMode('idle');
    setActiveEnrichIndex(0);
  }, []);

  // Bug 8: when an item is accepted/dismissed/snoozed, the optimistic mutation
  // removes it from `suggestions`, so `reviewQueue` shrinks. The next item
  // naturally slides into the current `activeReviewIndex` slot — incrementing
  // would skip it. For "skip" (no removal) we DO want to advance by one.
  const reviewQueueRef = useRef(reviewQueue);
  reviewQueueRef.current = reviewQueue;

  const advanceReview = useCallback((opts: { removed: boolean }) => {
    if (transitioning) return;
    setTransitioning(true);
    setReviewedCount((c) => c + 1);

    setTimeout(() => {
      const newLen = reviewQueueRef.current.length;
      setActiveReviewIndex((prev) => {
        const next = opts.removed ? prev : prev + 1;
        if (next >= newLen) {
          setBannerState('complete');
          setTriageMode('idle');
          return 0;
        }
        return next;
      });
      setTransitioning(false);
    }, 250);
  }, [transitioning]);

  // ── Triage card handlers (drive ReviewCommitmentCard) ─────────────────────
  const handleTriageAccept = useCallback((suggestion: AISuggestion) => {
    onSuggestionAccept(suggestion);
    advanceReview({ removed: true });
  }, [onSuggestionAccept, advanceReview]);

  const handleTriageSnooze = useCallback((id: string) => {
    snoozeCommitmentMutation.mutate({ id });
    advanceReview({ removed: true });
  }, [advanceReview, snoozeCommitmentMutation]);

  // NOTE: the active review card's dismiss routes to handleReviewGhostDismiss
  // (opens the reason dialog → dismissCommitmentMutation), same as the ghost
  // cards. The old handler here only advanced the index and never persisted the
  // dismiss, so items reappeared and the "N new" count never dropped.

  // Inline title edit on the review card — persists to the backend via
  // PATCH /api/commitments/{id}. Cache is optimistically updated inside
  // useUpdateCommitment, so the new title is visible before the round trip.
  const updateCommitmentMutation = useUpdateCommitment();
  const handleTriageTitleChange = useCallback((id: string, newTitle: string) => {
    updateCommitmentMutation.mutate({ id, payload: { title: newTitle } });
  }, [updateCommitmentMutation]);

  // ── Enrich handlers ────────────────────────────────────────────────────────
  const advanceEnrich = useCallback(() => {
    const remainingAfter = enrichQueue.length - 1;
    if (remainingAfter <= 0) {
      setTriageMode('idle');
      setActiveEnrichIndex(0);
    } else if (activeEnrichIndex >= remainingAfter) {
      setActiveEnrichIndex(remainingAfter - 1);
    }
  }, [enrichQueue.length, activeEnrichIndex]);

  const handleEnrichComplete = useCallback((id: string, data: EnrichmentGraduationData) => {
    const draft = enrichQueue.find((d) => d.id === id);
    if (!draft) return;
    graduateDraftMutation.mutate({
      id,
      payload: {
        score: data.score,
        fieldValues: data.fieldValues,
      },
    });
    toast.success(`"${draft.title.slice(0, 30)}${draft.title.length > 30 ? '...' : ''}" added as commitment`);
    advanceEnrich();
  }, [enrichQueue, graduateDraftMutation, advanceEnrich]);

  const handleEnrichSkip = useCallback((id: string) => {
    snoozeDraftMutation.mutate({ id });
    toast('Draft snoozed until tomorrow 8am');
    advanceEnrich();
  }, [snoozeDraftMutation, advanceEnrich]);

  const handleEnrichDismiss = useCallback((id: string) => {
    dismissDraftMutation.mutate(id);
    toast('Draft deleted');
    advanceEnrich();
  }, [dismissDraftMutation, advanceEnrich]);

  const activeTriageSuggestion =
    triageMode === 'reviewing' && reviewQueue[activeReviewIndex]
      ? reviewQueue[activeReviewIndex]
      : null;

  const activeEnrichDraft =
    triageMode === 'enriching' && enrichQueue[activeEnrichIndex]
      ? enrichQueue[activeEnrichIndex]
      : null;

  const draftsAgingCount = enrichQueue.filter(
    (d) => Date.now() - d.addedAt.getTime() > 3 * 24 * 60 * 60 * 1000
  ).length;

  const handleReviewGhostAccept = useCallback((suggestion: AISuggestion) => {
    onSuggestionAccept(suggestion);
    if (bannerState === 'reviewing') {
      advanceReview({ removed: true });
    }
  }, [onSuggestionAccept, bannerState, advanceReview]);

  // During review, X opens the reason dialog instead of dismissing immediately.
  const handleReviewGhostDismiss = useCallback((id: string) => {
    const sug = reviewQueue.find((s) => s.id === id) ?? suggestions.find((s) => s.id === id) ?? null;
    if (sug) {
      setReviewDismissModal({ suggestion: sug });
    } else {
      // Fallback: no suggestion found in queue, dismiss without reason
      onSuggestionDismiss(id);
      if (bannerState === 'reviewing') advanceReview({ removed: true });
    }
  }, [reviewQueue, suggestions, onSuggestionDismiss, bannerState, advanceReview]);

  const handleDismissDialogSubmit = useCallback(
    async (payload?: DismissCommitmentPayload) => {
      const sug = reviewDismissModal.suggestion;
      setReviewDismissModal({ suggestion: null });
      if (!sug) return;
      try {
        await dismissCommitmentMutation.mutateAsync({ id: sug.id, payload });
      } catch {
        // Mutation hook handles its own error toast.
      }
      if (bannerState === 'reviewing') advanceReview({ removed: true });
    },
    [reviewDismissModal.suggestion, dismissCommitmentMutation, bannerState, advanceReview]
  );

  const handleSuggestionEditClick = useCallback(
    (suggestion: AISuggestion) => {
      setReviewEditModal({ suggestion });
    },
    []
  );

  const handleEditPanelAccept = useCallback(
    async (overrides: AcceptCommitmentPayload) => {
      const sug = reviewEditModal.suggestion;
      setReviewEditModal({ suggestion: null });
      if (!sug) return;
      try {
        await acceptCommitmentMutation.mutateAsync({ id: sug.id, payload: overrides });
      } catch {
        // Mutation hook handles its own error toast.
      }
      if (bannerState === 'reviewing') advanceReview({ removed: true });
    },
    [reviewEditModal.suggestion, acceptCommitmentMutation, bannerState, advanceReview]
  );

  // Custom collision detection: prefer pointerWithin (cursor directly over a card),
  // fall back to closestCenter for drop zones like schedule slots
  const customCollision: CollisionDetection = useCallback((args) => {
    const pointerCollisions = pointerWithin(args);
    if (pointerCollisions.length > 0) return pointerCollisions;
    return closestCenter(args);
  }, []);

  const sensors = useSensors(
    useSensor(PointerSensor, {
      activationConstraint: {
        distance: 8,
      },
    }),
    useSensor(TouchSensor, {
      activationConstraint: {
        delay: 200,
        tolerance: 8,
      },
    }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    })
  );

  const handleDragStart = (event: DragStartEvent) => {
    const activeId = event.active.id as string;
    setActiveDragId(activeId);
    currentActiveIdRef.current = activeId;
    currentOverRef.current = null;
    setDropIndicator(null);
    if (activeId.startsWith('stat-card-')) {
      setIsDraggingStat(true);
    } else {
      setIsDraggingTask(tasks.some((t) => t.id === activeId));
    }
  };

  const dragCursorY = useRef<number>(0);
  // Store current over target from handleDragOver so handleDragMove can update indicator
  const currentOverRef = useRef<{ id: string; rect: { top: number; height: number; left: number } } | null>(null);
  const currentActiveIdRef = useRef<string | null>(null);

  // Compute drop indicator from current cursor + over target
  const updateDropIndicator = useCallback(() => {
    const overInfo = currentOverRef.current;
    const activeId = currentActiveIdRef.current;
    if (!overInfo || !activeId) { setDropIndicator(null); return; }

    const overId = overInfo.id;
    const isActiveTask = tasks.some((t) => t.id === activeId);
    const isOverTask = tasks.some((t) => t.id === overId);
    if (!isActiveTask || !isOverTask || activeId === overId) {
      setDropIndicator(null);
      return;
    }

    const activeTask = tasks.find((t) => t.id === activeId);
    const overTask = tasks.find((t) => t.id === overId);
    const cursorY = dragCursorY.current;
    const overRect = overInfo.rect;

    // Validate nesting constraints
    let nestValid = false;
    if (activeTask && overTask) {
      const noCycle = !wouldCreateCycle(activeId, overId, tasks);
      const maxDepth = getMaxDepthAfterNest(activeId, overId, tasks);
      nestValid = noCycle && maxDepth <= 3;
    }

    // Vertical → position only (50/50 split, full-row tolerance)
    let position: 'above' | 'below' = 'below';
    if (overRect && cursorY) {
      const relY = cursorY - overRect.top;
      position = (relY / overRect.height) < 0.5 ? 'above' : 'below';
    }

    // Horizontal → nest / promote intent (Workflowy-style)
    const NEST_THRESHOLD = overRect ? overRect.left + 48 : Infinity;
    const PROMOTE_THRESHOLD = overRect ? overRect.left - 8 : -Infinity;
    const wantsNest = dragCursorX.current > NEST_THRESHOLD;
    const wantsPromote = !!activeTask?.parentId && dragCursorX.current < PROMOTE_THRESHOLD;

    const indent = wantsNest && nestValid;
    const promote = !indent && wantsPromote;

    setDropIndicator({
      overTaskId: overId,
      position,
      indent,
      promote,
    });
  }, [tasks]);

  // Track cursor position during drag AND update indicator in real-time
  const handleDragMove = useCallback((event: DragMoveEvent) => {
    if (event.activatorEvent && 'clientX' in event.activatorEvent) {
      const initialX = (event.activatorEvent as MouseEvent).clientX;
      const initialY = (event.activatorEvent as MouseEvent).clientY;
      dragCursorX.current = initialX + (event.delta?.x ?? 0);
      dragCursorY.current = initialY + (event.delta?.y ?? 0);
    }
    // Re-compute indicator on every move (cursor Y may have changed within same card)
    updateDropIndicator();
  }, [updateDropIndicator]);

  // When over target changes, store it and update indicator
  const handleDragOver = useCallback((event: DragOverEvent) => {
    const { active, over } = event;
    currentActiveIdRef.current = active.id.toString();
    if (!over) {
      currentOverRef.current = null;
      setDropIndicator(null);
      return;
    }
    currentOverRef.current = {
      id: over.id.toString(),
      rect: { top: over.rect.top, height: over.rect.height, left: over.rect.left },
    };
    updateDropIndicator();
  }, [updateDropIndicator]);

  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    const currentDropIndicator = dropIndicator;
    setActiveDragId(null);
    setIsDraggingTask(false);
    setIsDraggingStat(false);
    setDropIndicator(null);
    currentOverRef.current = null;
    currentActiveIdRef.current = null;

    if (!over) return;

    const activeId = active.id.toString();
    const overId = over.id.toString();

    if (activeId.startsWith('stat-card-') && overId === 'stat-remove-zone') {
      const statId = activeId.replace('stat-card-', '') as StatCardId;
      onRemoveStat?.(statId);
      return;
    }
    if (activeId.startsWith('stat-card-')) return;

    if (overId.startsWith('schedule-slot-')) {
      const { hour, date } = over.data.current as { hour: number; date: Date };
      const task = tasks.find((t) => t.id === activeId);
      if (task && onTaskUpdate) {
        onTaskUpdate({
          ...task,
          scheduledTime: {
            date,
            startHour: hour,
            durationMinutes: task.estimatedMinutes || 30,
          },
        });
        return;
      }
    }

    if (overId.startsWith('section-')) {
      const status = over.data.current?.status as TaskStatus;
      const suggestion = suggestions.find((s) => s.id === activeId);
      if (suggestion && status) {
        onSuggestionDropToSection(suggestion, status);
      }
      return;
    }

    const isActiveSuggestion = suggestions.some((s) => s.id === activeId);
    const isOverSuggestion = suggestions.some((s) => s.id === overId);
    
    if (isActiveSuggestion && isOverSuggestion && activeId !== overId) {
      const oldIndex = suggestions.findIndex((s) => s.id === activeId);
      const newIndex = suggestions.findIndex((s) => s.id === overId);
      if (oldIndex !== -1 && newIndex !== -1) {
        onSuggestionReorder(arrayMove(suggestions, oldIndex, newIndex));
      }
      return;
    }

    const isActiveTask = tasks.some((t) => t.id === activeId);
    const isOverTask = tasks.some((t) => t.id === overId);
    
    if (isActiveTask && isOverTask && activeId !== overId) {
      const activeTask = tasks.find((t) => t.id === activeId)!;
      const overTask = tasks.find((t) => t.id === overId)!;

      // Trust the visual indicator — what the user saw is what happens
      const shouldNest = !!currentDropIndicator?.indent;

      // ── Promote (un-nest) ──────────────────────────────────────────────────
      if (currentDropIndicator?.promote && activeTask.parentId) {
        nestTaskMutation.mutate({
          taskId: activeId,
          parentId: null,
          childPosition: 0,
        });
        toast.success(`"${activeTask.title}" promoted to top level`);
        return;
      }

      // ── Nest as child task (non-destructive) ──────────────────────────────
      if (shouldNest) {
        const parentTask = overTask;

        // Count existing children to determine position
        const childCount = tasks.filter((t) => t.parentId === overId).length;

        nestTaskMutation.mutate({
          taskId: activeId,
          parentId: overId,
          childPosition: childCount,
        });

        toast.success(`"${activeTask.title}" nested under "${parentTask.title}"`);
        return;
      }

      // ── Reorder within the manual agenda ────────────────────────────────
      // If the dragged task is a child, promote it to root first so it can join
      // the flat agenda, then fall through to the agenda reorder below.
      if (activeTask.parentId) {
        nestTaskMutation.mutate({ taskId: activeId, parentId: null, childPosition: 0 });
      }

      // Build the ordered agenda (excluding the dragged task), splice the dragged
      // task in at the drop position, and renumber the whole agenda server-side
      // (agendaOrder = index+1). Replaces the old priority-interpolation reorder.
      {
        const orderedIds = tasks
          .filter((t) => t.status !== 'completed' && t.status !== 'pending' && t.agendaOrder != null && !t.parentId && t.id !== activeId)
          .sort((a, b) => (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity))
          .map((t) => t.id);
        const overPos = orderedIds.indexOf(overId);
        if (overPos === -1) {
          orderedIds.push(activeId);
        } else {
          const isAbove = currentDropIndicator?.position === 'above';
          orderedIds.splice(isAbove ? overPos : overPos + 1, 0, activeId);
        }
        reorderAgendaMutation.mutate({ orderedTaskIds: orderedIds });
        if (focusListRef.current.includes(overId)) pinTaskToFocus(activeId);
      }
      return;
    }
  };

  const activeSuggestion = suggestions.find((s) => s.id === activeDragId);
  const activeTask = tasks.find((t) => t.id === activeDragId);

  const handleReactivatePending = useCallback((task: Task) => {
    if (onTaskUpdate) {
      onTaskUpdate({
        ...task,
        status: 'needs-attention',
        showBlockerPrompt: false,
      });
    }
  }, [onTaskUpdate]);

  // Open the Awaiting view (optionally preset to "to nudge" / "late"). The bare
  // cell click toggles focus↔pending; a sub-count click forces pending + preset.
  const handleOpenPending = useCallback((filter: 'all' | 'nudge' | 'late' = 'all') => {
    setTriageMode('idle');
    setDueDateFilter('all');
    if (filter === 'all') {
      setDashboardView((v) => (v === 'pending' ? 'focus' : 'pending'));
      setAwaitingInitialFilter('all');
    } else {
      setDashboardView('pending');
      setAwaitingInitialFilter(filter);
    }
  }, []);

  // Filter the focus list by due date. Cell click = both (due + late); sub-counts narrow.
  // Clicking the active filter again clears it.
  const handleOpenToday = useCallback((mode: 'all' | 'due' | 'late' = 'all') => {
    const filter = mode === 'all' ? 'today' : mode;
    setTriageMode('idle');
    setDashboardView('focus');
    setAwaitingInitialFilter('all');
    setDueDateFilter((prev) => (prev === filter ? 'all' : filter));
  }, []);

  const handleBackToFocus = useCallback(() => {
    setDashboardView('focus');
    setDueDateFilter('all');
  }, []);

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={customCollision}
      autoScroll={{ threshold: { x: 0, y: 0.2 } }}
      onDragStart={handleDragStart}
      onDragMove={handleDragMove}
      onDragOver={handleDragOver}
      onDragEnd={handleDragEnd}
    >
      <div className={cn('flex', uiV4 ? 'h-screen' : 'h-[calc(100vh-64px)]')}>
        <div
          className="flex-1 overflow-y-auto p-6 space-y-4 transition-all duration-300 ease-[cubic-bezier(0.25,1,0.5,1)]"
          onClick={(e) => {
            if (!detailPanelTask || !onDetailPanelClose) return;
            // Close panel when clicking empty dashboard space (not on a task card or interactive element)
            const target = e.target as HTMLElement;
            if (target.closest('[data-task-card], button, a, input, textarea, [role="dialog"]')) return;
            onDetailPanelClose();
          }}
        >
        {/* UI v4 (localStorage `togi_ui_v4`): My commitments replaces the header, strip and PriorityList */}
        {uiV4 && v4Page === 'woo' ? (
          <WaitingOnOthers
            tasks={allTasks ?? tasks}
            selectedId={detailPanelTask?.id}
            onSelect={onTaskEdit}
            onToggleDone={onTaskComplete}
            onClosePanel={onDetailPanelClose}
          />
        ) : uiV4 && dashboardView === 'focus' ? (
          <MyCommitments
            tasks={allTasks ?? tasks}
            selectedId={detailPanelTask?.id}
            onSelect={onTaskEdit}
            onToggleDone={onTaskComplete}
            onClosePanel={onDetailPanelClose}
          />
        ) : (
        <div className="space-y-4 min-w-0">
          <div className="flex min-w-0 items-center gap-2">
            <h2 className="text-lg font-semibold text-foreground">Commitments</h2>
            {/* Collapsed strip — inline next to heading */}
            {stripCollapsed && (
              <div className="ml-1">
                <ExecutionIntelligenceStrip
                  tasks={tasks}
                  newCount={suggestions.length}
                  unscoredCount={unscoredTasks.length}
                  unscoredAgingCount={unscoredAgingCount}
                  draftsCount={enrichQueue.length}
                  draftsAgingCount={draftsAgingCount}
                  onStartReview={handleStartReview}
                  onExitReview={handleExitReview}
                  onStartEnrich={handleStartEnrich}
                  onExitEnrich={handleExitEnrich}
                  onOpenPending={handleOpenPending}
                  onOpenToday={handleOpenToday}
                  isPendingActive={dashboardView === 'pending'}
                  isTodayActive={dashboardView === 'focus' && dueDateFilter !== 'all'}
                  triageMode={triageMode}
                  reviewCurrent={reviewedCount + 1}
                  reviewTotal={reviewQueue.length}
                  enrichCurrent={activeEnrichIndex + 1}
                  enrichTotal={enrichQueue.length}
                  orderCount={unorderedTasks.length}
                  onStartOrdering={() => { setDueDateFilter('all'); setTriageMode('ordering'); }}
                  onExitOrdering={() => setTriageMode('idle')}
                  collapsed={true}
                  onCollapsedChange={setStripCollapsed}
                />
              </div>
            )}
            {!showSchedule && (
              <button
                onClick={() => setShowSchedule(true)}
                className="p-1.5 rounded-md text-muted-foreground hover:text-accent hover:bg-accent/10 transition-colors"
                title="Show schedule"
              >
                <CalendarDays className="w-4 h-4" />
              </button>
            )}
            {/* Focus / All toggle — only show when not in pending view */}
            {dashboardView === 'focus' && (
              <div className="ml-auto flex items-center gap-0 text-sm border border-border/60 rounded-md overflow-hidden">
                {(['focus', 'all'] as const).map((mode) => (
                  <button
                    key={mode}
                    onClick={() => setListViewMode(mode)}
                    className={cn(
                      'px-2.5 py-1 transition-colors capitalize',
                      listViewMode === mode
                        ? 'bg-muted/80 text-foreground font-medium'
                        : 'text-muted-foreground hover:text-foreground hover:bg-muted/30'
                    )}
                    style={{ fontSize: 13 }}
                  >
                    {mode === 'focus' ? 'Focus' : 'All'}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Execution Intelligence Strip — expanded */}
          {!stripCollapsed && (
            <ExecutionIntelligenceStrip
              tasks={tasks}
              newCount={suggestions.length}
              unscoredCount={unscoredTasks.length}
              unscoredAgingCount={unscoredAgingCount}
              draftsCount={enrichQueue.length}
              draftsAgingCount={draftsAgingCount}
              onStartReview={handleStartReview}
              onExitReview={handleExitReview}
              onStartEnrich={handleStartEnrich}
              onExitEnrich={handleExitEnrich}
              onOpenPending={handleOpenPending}
              onOpenToday={handleOpenToday}
              isPendingActive={dashboardView === 'pending'}
              isTodayActive={dashboardView === 'focus' && dueDateFilter !== 'all'}
              triageMode={triageMode}
              reviewCurrent={reviewedCount + 1}
              reviewTotal={reviewQueue.length}
              enrichCurrent={activeEnrichIndex + 1}
              enrichTotal={enrichQueue.length}
              orderCount={unorderedTasks.length}
              onStartOrdering={() => { setDueDateFilter('all'); setTriageMode('ordering'); }}
              onExitOrdering={() => setTriageMode('idle')}
              collapsed={false}
              onCollapsedChange={setStripCollapsed}
            />
          )}

          {/* Active Filter Banner (non-priority filters) */}
          {activeFilter && dashboardView === 'focus' && (
            <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-accent/5 border border-accent/20">
              <Filter className="w-3.5 h-3.5 text-accent" />
              <span className="text-xs font-medium text-foreground">
                Showing: {activeFilter === 'completed' ? 'Completed tasks' : activeFilter === 'created' ? 'Recently added tasks' : activeFilter.startsWith('priority-') ? `${activeFilter.replace('priority-', '').charAt(0).toUpperCase() + activeFilter.replace('priority-', '').slice(1)} priority tasks` : activeFilter}
              </span>
              <button
                onClick={() => setActiveFilter(null)}
                className="ml-auto p-0.5 rounded hover:bg-accent/10 text-muted-foreground hover:text-foreground transition-colors"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          )}

          {/* Due-date filter banner removed — the PriorityList section header
              ("Due today + overdue · Showing N") already labels the active filter,
              and the "Today" stat cell toggles it off. */}

          {/* "To order" queue — unordered tasks awaiting an agenda position */}
          {triageMode === 'ordering' && (
            <ToOrderLane
              tasks={unorderedTasks}
              agendaCount={orderedCount}
              onSetPosition={(taskId, position) => setAgendaPositionMutation.mutate({ id: taskId, position })}
              onDismiss={onDismissUnscored}
            />
          )}

          {/* List content — swaps between focus and pending */}
          <PriorityList
            tasks={tasks}
            allTasks={allTasks}
            searchActive={searchActive}
            suggestions={suggestions}
            onTaskComplete={onTaskComplete}
            onTaskEdit={onTaskEdit}
            onTaskUpdate={onTaskUpdate}
            onSuggestionAccept={triageMode === 'reviewing' ? handleReviewGhostAccept : onSuggestionAccept}
            onSuggestionEdit={handleSuggestionEditClick}
            onSuggestionDismiss={triageMode === 'reviewing' ? handleReviewGhostDismiss : onSuggestionDismiss}
            onSuggestionReorder={onSuggestionReorder}
            focusedTaskId={focusedTaskId}
            activeReviewSuggestionId={activeReviewSuggestionId}
            isInReviewMode={triageMode === 'reviewing' || triageMode === 'enriching'}
            onClearAiPlaced={onClearAiPlaced}
            viewMode={listViewMode}
            onViewModeChange={setListViewMode}
            dashboardView={dashboardView}
            dueDateFilter={dueDateFilter}
            awaitingInitialFilter={awaitingInitialFilter}
            awaitingInitialOpenId={initialAwaitingTaskId}
            onBackToFocus={handleBackToFocus}
            onReactivatePending={handleReactivatePending}
            onTaskDelete={onDetailPanelDelete}
            dropIndicator={dropIndicator}
            activeDragId={activeDragId}
            onFocusIdsChange={(ids: string[]) => { focusListRef.current = ids; }}
            pinnedFocusIds={pinnedFocusIds}
            activeTriageSuggestion={activeTriageSuggestion}
            onTriageAccept={handleTriageAccept}
            onTriageSnooze={handleTriageSnooze}
            onTriageDismiss={handleReviewGhostDismiss}
            onTriageTitleChange={handleTriageTitleChange}
            onExitReview={handleExitReview}
            activeEnrichDraft={activeEnrichDraft}
            enrichQueue={triageMode === 'enriching' ? enrichQueue : undefined}
            activeEnrichIndex={activeEnrichIndex}
            onEnrichComplete={handleEnrichComplete}
            onEnrichSkip={handleEnrichSkip}
            onEnrichDismiss={handleEnrichDismiss}
            onExitEnrich={handleExitEnrich}
          />
        </div>
        )}
        </div>

        {/* Right sidebar: Detail Panel takes priority over Schedule */}
        <AnimatePresence mode="wait">
          {detailPanelTask && onDetailPanelClose && onDetailPanelUpdate && onDetailPanelComplete && onDetailPanelOpenTask ? (
            <TaskDetailPanel
              key="detail-panel"
              task={detailPanelTask}
              open={!!detailPanelTask}
              onClose={onDetailPanelClose}
              onUpdate={onDetailPanelUpdate}
              onOpenTask={onDetailPanelOpenTask}
              onComplete={onDetailPanelComplete}
              onDelete={onDetailPanelDelete}
              onSetAgendaPosition={(id, position) => setAgendaPositionMutation.mutate({ id, position })}
              displayNumber={detailPanelDisplayNumber}
            />
          ) : showSchedule ? (
            <ScheduleSidebar
              key="schedule-sidebar"
              tasks={tasks}
              onTaskUpdate={onTaskUpdate}
              onClose={() => setShowSchedule(false)}
            />
          ) : null}
        </AnimatePresence>
      </div>

      {/* Drag Overlay */}
      <DragOverlay
        dropAnimation={{
          duration: 250,
          easing: 'cubic-bezier(0.18, 0.67, 0.6, 1.22)',
        }}
      >
        <AnimatePresence>
          {activeSuggestion && (
            <motion.div 
              initial={{ scale: 0.95, opacity: 0, rotate: 0 }}
              animate={{ scale: 1.02, opacity: 1, rotate: 2 }}
              exit={{ scale: 0.95, opacity: 0 }}
              transition={{ type: 'spring', stiffness: 400, damping: 25 }}
              className="bg-card border-2 border-togi-violet rounded-xl p-4 max-w-sm cursor-grabbing"
              style={{ 
                boxShadow: '0 20px 40px -10px rgba(0,0,0,0.25), 0 0 20px rgba(139,92,246,0.3)',
              }}
            >
              <div className="flex items-center gap-2 mb-2">
                <GripVertical className="w-4 h-4 text-muted-foreground" />
                <span className="flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded-full gradient-ai text-white">
                  <Sparkles className="w-3 h-3" />
                  AI Suggestion
                </span>
              </div>
              <h3 className="text-sm font-medium text-foreground">{activeSuggestion.title}</h3>
              <p className="text-xs text-muted-foreground mt-1">
                Drop into a section to add as task
              </p>
            </motion.div>
          )}
          {activeTask && (() => {
            const childCount = getDescendantIds(activeTask.id, tasks).length;
            return (
              <motion.div
                initial={{ scale: 0.98, opacity: 0, rotate: 0 }}
                animate={{ scale: 1.025, opacity: 1, rotate: 1.2 }}
                exit={{ scale: 0.98, opacity: 0, rotate: 0 }}
                transition={{ type: 'spring', stiffness: 480, damping: 28 }}
                className={cn(
                  'bg-card border border-border border-l-[3px] rounded-lg px-3 py-2.5 cursor-grabbing relative',
                )}
                style={{
                  width: 720,
                  maxWidth: '90vw',
                  borderLeftColor: `hsl(${getPriorityColor(activeTask.priority)})`,
                  boxShadow:
                    '0 24px 48px -12px rgba(15, 23, 42, 0.28), 0 8px 20px -6px rgba(15, 23, 42, 0.18), 0 0 0 1px rgba(124, 92, 252, 0.08)',
                  backdropFilter: 'blur(6px)',
                }}
              >
                <div className="flex items-start gap-3">
                  <GripVertical className="w-3.5 h-3.5 text-muted-foreground mt-1 shrink-0" />
                  <div className="w-4 h-4 rounded-full border-2 border-muted-foreground/30 mt-0.5 shrink-0" />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-foreground truncate">
                        {activeTask.title}
                      </span>
                    </div>
                    {activeTask.description && (
                      <p className="text-xs text-muted-foreground mt-0.5 line-clamp-1">
                        {activeTask.description}
                      </p>
                    )}
                  </div>
                  {childCount > 0 && (
                    <span
                      className="text-[10px] font-semibold px-2 py-0.5 rounded-full shrink-0"
                      style={{
                        backgroundColor: 'rgba(124, 92, 252, 0.12)',
                        color: 'rgb(124, 92, 252)',
                      }}
                    >
                      +{childCount}
                    </span>
                  )}
                </div>
              </motion.div>
            );
          })()}
        </AnimatePresence>
      </DragOverlay>

      {/* Review-mode feedback dialogs */}
      <DismissReasonDialog
        open={!!reviewDismissModal.suggestion}
        suggestionTitle={reviewDismissModal.suggestion?.title ?? ''}
        onCancel={() => setReviewDismissModal({ suggestion: null })}
        onSubmit={handleDismissDialogSubmit}
      />
      {reviewEditModal.suggestion && (
        <SuggestionEditPanel
          open={!!reviewEditModal.suggestion}
          suggestion={reviewEditModal.suggestion}
          onCancel={() => setReviewEditModal({ suggestion: null })}
          onAccept={handleEditPanelAccept}
        />
      )}
    </DndContext>
  );
}
