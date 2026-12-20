import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import type { StatCardId } from '@/components/layout/Header';
import { cn } from '@/lib/utils';
import { Sidebar } from '@/components/layout/Sidebar';
import { Header } from '@/components/layout/Header';
import { Dashboard } from '@/components/dashboard/Dashboard';
import { CalendarPlanner } from '@/components/calendar/CalendarPlanner';
import { AnalyticsDashboard } from '@/components/analytics/AnalyticsDashboard';
import { Analytics } from '@/components/v4/Analytics';
import { MorningRecap } from '@/components/recap/MorningRecap';
import { AddTaskModal, type NewTaskInput } from '@/components/modals/AddTaskModal';
import { ReorderWheel } from '@/components/tasks/ReorderWheel';
import { ImportCsvModal } from '@/components/tasks/ImportCsvModal';
import { FocusMode } from '@/components/tasks/FocusMode';
import { ChatSidebar } from '@/components/agent/ChatSidebar';
import { ChatToggleButton } from '@/components/agent/ChatToggleButton';
import { Task, AISuggestion, TaskStatus } from '@/types/task';
import { useKeyboardNavigation } from '@/hooks/useKeyboardNavigation';
import {
  useTasks,
  useCommitments,
  useUpdateTask,
  useCompleteTask,
  useCreateTask,
  useAcceptCommitment,
  useDismissCommitment,
  useReorderTasks,
  useDeleteTask,
  useSetAgendaPosition,
} from '@/hooks/useApi';
import { tasksApi, type AgendaItem } from '@/lib/api';
import { numberToBackendPriority, uiStatusToBackend } from '@/lib/mappers';
import { useDueReminders } from '@/hooks/useDueReminders';
import {
  showTaskCompletedToast,
} from '@/components/ui/undo-toast';
import { toast } from 'sonner';
import { Loader2 } from 'lucide-react';
import { getUiV4Enabled, isDiscardableBlank, isDone, isWoo, isYours, wooDueCounts } from '@/components/v4/rules';

// UI-only overlay: properties that exist only in the frontend
// Note: pendingSince/blocker are now persisted on the backend (Task.flags JSONB)
// so they are NOT in this overlay anymore.
interface TaskUIOverlay {
  showBlockerPrompt?: boolean;
  aiPlaced?: boolean;
  aiPlacedAt?: Date;
  scheduledTime?: Task['scheduledTime'];
}

const Index = () => {
  const [activeView, setActiveView] = useState('dashboard');
  const [showRecap, setShowRecap] = useState(false);
  const [showAddModal, setShowAddModal] = useState(false);
  const [showImportModal, setShowImportModal] = useState(false);
  const [chatOpen, setChatOpen] = useState(false);
  const [focusModeTaskId, setFocusModeTaskId] = useState<string | null>(null);
  const [detailPanelTaskId, setDetailPanelTaskId] = useState<string | null>(null);
  // Deep-link target (extension ?task=) for a pending task → opens the Awaiting view.
  const [deepLinkAwaitingId, setDeepLinkAwaitingId] = useState<string | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const [sidebarExpanded, setSidebarExpanded] = useState(() => {
    const stored = localStorage.getItem('togi-sidebar-expanded');
    return stored !== null ? stored === 'true' : true;
  });

  // Track whether the user has manually toggled the sidebar this session.
  const userOverrideRef = useRef(false);

  const handleSidebarExpandedChange = useCallback((expanded: boolean) => {
    userOverrideRef.current = true;
    setSidebarExpanded(expanded);
    localStorage.setItem('togi-sidebar-expanded', String(expanded));
  }, []);

  // Auto-collapse/expand based on viewport width (1024px breakpoint)
  useEffect(() => {
    const BREAKPOINT = 1024;
    const mql = window.matchMedia(`(max-width: ${BREAKPOINT - 1}px)`);

    const handleChange = () => {
      if (userOverrideRef.current) return;
      if (focusModeTaskId) return;
      const shouldCollapse = window.innerWidth < BREAKPOINT;
      setSidebarExpanded(!shouldCollapse);
    };

    const stored = localStorage.getItem('togi-sidebar-expanded');
    if (stored === null) handleChange();

    mql.addEventListener('change', handleChange);
    return () => mql.removeEventListener('change', handleChange);
  }, [focusModeTaskId]);

  const [statsOrder, setStatsOrder] = useState<StatCardId[]>(['activity', 'priority', 'time-queued']);
  const [searchQuery, setSearchQuery] = useState('');

  // Global keyboard shortcuts (N = new task, Escape = close panels/modals)
  useEffect(() => {
    const handleGlobalKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      const isTyping = target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable;

      if (e.key === 'Escape') {
        if (isTyping) { (target as HTMLElement).blur(); return; } // Esc in a field only leaves the field
        if (target?.closest('[role="dialog"], [role="menu"]')) return; // Radix owns Esc inside its popovers/dialogs
        if (detailPanelTaskId) { closeDetailPanel(); return; }
        if (showAddModal) { setShowAddModal(false); return; }
        if (focusModeTaskId) { setFocusModeTaskId(null); return; }
        if (chatOpen) { setChatOpen(false); return; }
        if (showRecap) { setShowRecap(false); return; }
      }

      if (isTyping) return;

      if (e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        setShowAddModal(true);
      }
    };

    window.addEventListener('keydown', handleGlobalKeyDown);
    return () => window.removeEventListener('keydown', handleGlobalKeyDown);
    // closeDetailPanel only reads refs (blank id, live tasks), so the captured closure is never stale.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailPanelTaskId, showAddModal, focusModeTaskId, chatOpen, showRecap]);

  // --- Server State ---
  const { data: serverTasks = [], isLoading: tasksLoading } = useTasks();
  const { data: suggestions = [], isLoading: suggestionsLoading } = useCommitments();

  // In-app reminder surfacing (no email/background dispatch) — toasts due reminders.
  useDueReminders(serverTasks);

  const updateTaskMutation = useUpdateTask();
  const completeTaskMutation = useCompleteTask();
  const createTaskMutation = useCreateTask();
  const acceptSuggestionMutation = useAcceptCommitment();
  const dismissSuggestionMutation = useDismissCommitment();
  const reorderTasksMutation = useReorderTasks();
  const deleteTaskMutation = useDeleteTask();
  const setAgendaPositionMutation = useSetAgendaPosition();

  // Reorder wheel for a just-added task ("Add & place…"): pick its agenda #.
  const [placing, setPlacing] = useState<{ id: string; title: string; agenda: AgendaItem[] } | null>(null);

  // --- UI-only overlay state (not persisted to backend) ---
  const [taskOverlays, setTaskOverlays] = useState<Record<string, TaskUIOverlay>>({});

  // UI v4 sidebar badges (open yours · open waiting-on, amber when one is late — same rule as the page: explicit dates only).
  const v4Counts = useMemo(() => {
    if (!getUiV4Enabled()) return undefined;
    const open = serverTasks.filter((t) => !isDone(t));
    const waiting = open.filter(isWoo);
    return { mine: open.filter(isYours).length, waiting: waiting.length, waitingLate: wooDueCounts(waiting).late > 0 };
  }, [serverTasks]);

  // Merge server tasks with UI overlays
  const tasks = useMemo(() =>
    serverTasks.map((t) => ({
      ...t,
      ...taskOverlays[t.id],
    })),
    [serverTasks, taskOverlays]
  );

  // Deep-link from the extension: ?task=<id> opens the matching detail panel —
  // the Awaiting view for a pending task, otherwise the main task detail.
  useEffect(() => {
    const taskId = searchParams.get('task');
    if (!taskId || tasksLoading) return;
    const task = tasks.find((t) => t.id === taskId);
    if (!task) return;
    if (task.status === 'pending' && !getUiV4Enabled()) {
      setDeepLinkAwaitingId(taskId);  // legacy Awaiting view
    } else {
      if (task.status === 'pending') setActiveView('waiting');  // v4: the WOO page + its panel
      setDetailPanelTaskId(taskId);
    }
    searchParams.delete('task');
    setSearchParams(searchParams, { replace: true });
  }, [searchParams, tasks, tasksLoading, setSearchParams]);

  // Filter tasks and suggestions based on search query
  const filteredTasks = useMemo(() => {
    if (!searchQuery.trim()) return tasks;
    const q = searchQuery.toLowerCase();
    return tasks.filter(
      (t) =>
        t.title.toLowerCase().includes(q) ||
        t.description?.toLowerCase().includes(q) ||
        t.notes?.toLowerCase().includes(q)
    );
  }, [tasks, searchQuery]);

  const filteredSuggestions = useMemo(() => {
    if (!searchQuery.trim()) return suggestions;
    const q = searchQuery.toLowerCase();
    return suggestions.filter(
      (s) =>
        s.title.toLowerCase().includes(q) ||
        s.description?.toLowerCase().includes(q)
    );
  }, [suggestions, searchQuery]);

  // Derive from live tasks so panels always reflect latest server/optimistic state
  const detailPanelTask = detailPanelTaskId
    ? (tasks.find((t) => t.id === detailPanelTaskId) ?? null)
    : null;
  // UI v4 blank add: the composer's "+" / More options create an untitled task and open it. That
  // one row — and only that one — is discarded when the user leaves it still untitled, with no
  // subtasks and no backing commitment (`isDiscardableBlank`): on close, Esc, opening another row
  // or switching view. Refs, so the Esc handler's closure never judges a stale task list.
  const tasksRef = useRef(tasks);
  useEffect(() => { tasksRef.current = tasks; }, [tasks]);
  const blankTaskIdRef = useRef<string | null>(null);
  const discardBlankMutation = useDeleteTask({ silent: true });
  const discardBlank = (keepId?: string | null) => {
    const id = blankTaskIdRef.current;
    if (!id || id === keepId) return;
    blankTaskIdRef.current = null;
    if (isDiscardableBlank(tasksRef.current, id)) discardBlankMutation.mutate(id);
  };
  const closeDetailPanel = () => {
    discardBlank();
    setDetailPanelTaskId(null);
  };

  const focusModeTask = focusModeTaskId
    ? (tasks.find((t) => t.id === focusModeTaskId) ?? null)
    : null;

  // Keyboard navigation for tasks
  const activeTasks = tasks.filter((t) => t.status !== 'completed');
  const { focusedId: focusedTaskId, isNavigating } = useKeyboardNavigation({
    items: activeTasks,
    onComplete: (id) => handleTaskComplete(id),
    onEdit: (id) => {
      const task = tasks.find((t) => t.id === id);
      if (task) handleOpenDetailPanel(task);
    },
    enabled: activeView === 'dashboard' && !showRecap && !showAddModal && !focusModeTaskId && !detailPanelTaskId,
  });

  const handleTaskComplete = (id: string) => {
    const task = tasks.find((t) => t.id === id);
    if (!task) return;

    const wasCompleted = task.status === 'completed';
    completeTaskMutation.mutate(id);

    if (!wasCompleted) {
      showTaskCompletedToast(task.title, () => {
        // Undo: toggle back
        completeTaskMutation.mutate(id);
      });
    }
  };

  const handleOpenDetailPanel = (task: Task, opts?: { blank?: boolean }) => {
    discardBlank(task.id);
    if (opts?.blank) blankTaskIdRef.current = task.id;
    setDetailPanelTaskId(task.id);
  };

  const handleTaskUpdate = (updatedTask: Task) => {
    const currentTask = tasks.find((t) => t.id === updatedTask.id);

    // Detect scheduledTime changes and route to dedicated handlers
    const hadScheduledTime = !!currentTask?.scheduledTime;
    const hasScheduledTime = !!updatedTask.scheduledTime;
    const scheduledTimeChanged =
      hasScheduledTime !== hadScheduledTime ||
      (hasScheduledTime &&
        hadScheduledTime &&
        (updatedTask.scheduledTime!.startHour !== currentTask?.scheduledTime?.startHour ||
          updatedTask.scheduledTime!.durationMinutes !== currentTask?.scheduledTime?.durationMinutes ||
          updatedTask.scheduledTime!.date.getTime() !== currentTask?.scheduledTime?.date.getTime()));

    if (scheduledTimeChanged) {
      if (hasScheduledTime) {
        const { date, startHour, durationMinutes } = updatedTask.scheduledTime!;
        handleTaskSchedule(updatedTask.id, date, startHour, durationMinutes);
      } else {
        handleTaskUnschedule(updatedTask.id);
      }
      return;
    }

    // Toggle the inline blocker prompt on the row when transitioning into/out of pending.
    if (updatedTask.status === 'pending' && currentTask?.status !== 'pending') {
      setTaskOverlays((prev) => ({
        ...prev,
        [updatedTask.id]: {
          ...prev[updatedTask.id],
          showBlockerPrompt: true,
        },
      }));
    } else if (updatedTask.status !== 'pending' && currentTask?.status === 'pending') {
      setTaskOverlays((prev) => ({
        ...prev,
        [updatedTask.id]: {
          ...prev[updatedTask.id],
          showBlockerPrompt: false,
        },
      }));
    }

    // pendingSince/blocker persisted in backend Task.flags JSONB so they survive
    // any subsequent refetch triggered by editing a different task. Stamp now
    // when transitioning into pending if the caller didn't supply one.
    const becomingPending = updatedTask.status === 'pending' && currentTask?.status !== 'pending';
    const pendingSinceToSend = becomingPending
      ? (updatedTask.pendingSince ?? new Date())
      : updatedTask.pendingSince;

    updateTaskMutation.mutate({
      id: updatedTask.id,
      updates: {
        title: updatedTask.title,
        description: updatedTask.description,
        priority: updatedTask.priority,
        status: updatedTask.status,
        estimatedMinutes: updatedTask.estimatedMinutes,
        dueDate: updatedTask.dueDate,
        reminderDate: updatedTask.reminderDate,
        notes: updatedTask.notes,
        ...(pendingSinceToSend !== undefined ? { pendingSince: pendingSinceToSend } : {}),
        ...(updatedTask.blocker !== undefined ? { blocker: updatedTask.blocker } : {}),
        ...(updatedTask.awaitingParty !== undefined ? { awaitingParty: updatedTask.awaitingParty } : {}),
        ...(updatedTask.link !== currentTask?.link ? { link: updatedTask.link } : {}),
        ...(updatedTask.linkLabel !== currentTask?.linkLabel ? { linkLabel: updatedTask.linkLabel } : {}),
        ...(updatedTask.area !== currentTask?.area ? { area: updatedTask.area } : {}),
      },
    });
  };

  const handleTaskSnooze = (task: Task) => {
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    tomorrow.setHours(9, 0, 0, 0);

    handleTaskUpdate({ ...task, dueDate: tomorrow });
    toast.success('Snoozed until tomorrow');
  };

  const handleTaskSchedule = (taskId: string, date: Date, startHour: number, durationMinutes: number) => {
    const dueDate = new Date(date);
    const hours = Math.floor(startHour);
    const minutes = Math.round((startHour - hours) * 60);
    dueDate.setHours(hours, minutes, 0, 0);

    setTaskOverlays((prev) => ({
      ...prev,
      [taskId]: {
        ...prev[taskId],
        scheduledTime: { date, startHour, durationMinutes },
      },
    }));

    updateTaskMutation.mutate({
      id: taskId,
      updates: {
        status: 'scheduled',
        dueDate,
        estimatedMinutes: durationMinutes,
      },
    });
  };

  const handleTaskUnschedule = (taskId: string) => {
    setTaskOverlays((prev) => ({
      ...prev,
      [taskId]: {
        ...prev[taskId],
        scheduledTime: undefined,
      },
    }));

    updateTaskMutation.mutate({
      id: taskId,
      updates: {
        status: 'not-categorized',
      },
    });
  };

  const handleOpenFocusMode = (task: Task) => {
    setFocusModeTaskId(task.id);
  };

  const handleAddTask = (newTask: NewTaskInput, place = false) => {
    createTaskMutation.mutate(newTask, {
      onSuccess: async (createdTask) => {
        if (!place) return;
        // "Add & place…": the task was created unordered (in the "to order" queue);
        // open the reorder wheel so the user drops it at a chosen agenda #.
        try {
          const agenda = await tasksApi.getAgenda();
          setPlacing({ id: createdTask.id, title: createdTask.title || newTask.title, agenda });
        } catch {
          setPlacing({ id: createdTask.id, title: newTask.title, agenda: [] });
        }
      },
    });
  };

  const handleQuickAddTask = (title: string, status: TaskStatus) => {
    createTaskMutation.mutate({ title, status });
  };

  const handleQuickAddCommitment = useCallback((title: string, meta?: { dueDate?: Date; reminder?: Date }) => {
    createTaskMutation.mutate({
      title,
      status: 'not-categorized',
      ...(meta?.dueDate ? { dueDate: meta.dueDate.toISOString() } : {}),
    }, {
      onSuccess: (createdTask) => {
        if (meta?.reminder) {
          updateTaskMutation.mutate({
            id: createdTask.id,
            updates: { reminderDate: meta.reminder },
          });
        }
      },
    });
  }, [createTaskMutation, updateTaskMutation]);

  const handleSuggestionAccept = (suggestion: AISuggestion, _aiPlaced = false) => {
    acceptSuggestionMutation.mutate({
      id: suggestion.id,
      payload: {
        title: suggestion.title,
        description: suggestion.description,
        priority: numberToBackendPriority(suggestion.suggestedPriority),
        status: uiStatusToBackend(suggestion.suggestedStatus) as
          | 'not_categorized'
          | 'needs_attention'
          | 'pending'
          | 'scheduled'
          | 'completed',
        estimatedMinutes: suggestion.estimatedMinutes,
        dueDate: suggestion.suggestedDueDate?.toISOString(),
      },
    });
  };

  const handleClearAiPlaced = (taskId: string) => {
    setTaskOverlays((prev) => ({
      ...prev,
      [taskId]: { ...prev[taskId], aiPlaced: false },
    }));
  };

  const handleSuggestionEdit = (suggestion: AISuggestion) => {
    toast.info(`Editing suggestion: ${suggestion.title}`);
  };

  const handleSuggestionDismiss = (id: string, reason?: { reasonCategory?: string; reasonText?: string }) => {
    dismissSuggestionMutation.mutate({ id, payload: reason });
  };

  const handleSuggestionReorder = (_reorderedSuggestions: AISuggestion[]) => {
    // Suggestion reorder is UI-only for now (no backend endpoint)
  };

  const handleTaskReorder = (reorderedTasks: Task[]) => {
    const taskIds = reorderedTasks.map((t) => t.id);
    reorderTasksMutation.mutate({ taskIds });
  };

  const handleReorderTaskToPosition = (taskId: string, targetPosition: number, status: TaskStatus) => {
    const statusTasks = tasks.filter((t) => t.status === status);
    const taskToMove = statusTasks.find((t) => t.id === taskId);
    if (!taskToMove) return;

    const withoutTask = statusTasks.filter((t) => t.id !== taskId);
    const reordered = [
      ...withoutTask.slice(0, targetPosition),
      taskToMove,
      ...withoutTask.slice(targetPosition),
    ];
    const taskIds = reordered.map((t) => t.id);
    reorderTasksMutation.mutate({ taskIds, status: uiStatusToBackend(status) });
  };

  const handleSuggestionDropToSection = (suggestion: AISuggestion, status: TaskStatus) => {
    acceptSuggestionMutation.mutate({
      id: suggestion.id,
      payload: {
        title: suggestion.title,
        description: suggestion.description,
        priority: numberToBackendPriority(suggestion.suggestedPriority),
        status: uiStatusToBackend(status),
        estimatedMinutes: suggestion.estimatedMinutes,
        dueDate: suggestion.suggestedDueDate?.toISOString(),
      },
    });
  };

  const handleDismissUnscored = useCallback((taskId: string) => {
    deleteTaskMutation.mutate(taskId);
    toast.success('Item dismissed');
  }, [deleteTaskMutation]);

  // Loading state
  if (tasksLoading || suggestionsLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <div className="text-center">
          <Loader2 className="w-10 h-10 animate-spin text-togi-violet mx-auto mb-3" />
          <p className="text-muted-foreground">Loading your workspace...</p>
        </div>
      </div>
    );
  }

  // UI v4 list pages have no top bar: the composer is the first thing on the page (prototype);
  // search lives in the control row and the account menu in the sidebar footer.
  const v4ListPage = getUiV4Enabled() && (activeView === 'dashboard' || activeView === 'waiting' || activeView === 'analytics');

  return (
    <div className="min-h-screen bg-background">
      {/* Sidebar */}
      <Sidebar
        activeView={activeView}
        onViewChange={(v) => { if (blankTaskIdRef.current) closeDetailPanel(); setActiveView(v); }}
        v4Counts={v4Counts}
        onImportCsv={() => setShowImportModal(true)}
        expanded={sidebarExpanded}
        onExpandedChange={handleSidebarExpandedChange}
      />

      {/* Main Content - Adjusts for sidebar width */}
      <main
        className={cn(
          "transition-all duration-200 min-h-screen",
          sidebarExpanded ? "pl-52" : "pl-14"
        )}
      >
        {/* Header (legacy pages only, see v4ListPage) */}
        {!v4ListPage && <Header onAddTask={() => setShowAddModal(true)} onImportCsv={() => setShowImportModal(true)} onQuickAddCommitment={handleQuickAddCommitment} onSearch={setSearchQuery} statsOrder={statsOrder} onStatsOrderChange={setStatsOrder} />}

        {/* Main Content View */}
        {activeView === 'analytics' ? (
          getUiV4Enabled() ? <Analytics /> : <AnalyticsDashboard tasks={tasks} />
        ) : activeView === 'calendar' ? (
          <CalendarPlanner tasks={tasks} onTaskUpdate={handleTaskUpdate} />
        ) : (
          <Dashboard
            v4Page={activeView === 'waiting' ? 'woo' : 'mine'}
            tasks={filteredTasks}
            allTasks={tasks}
            searchActive={!!searchQuery.trim()}
            suggestions={filteredSuggestions}
            onTaskComplete={handleTaskComplete}
            onTaskEdit={handleOpenDetailPanel}
            onTaskUpdate={handleTaskUpdate}
            onTaskSnooze={handleTaskSnooze}
            onOpenFocusMode={handleOpenFocusMode}
            onTaskReorder={handleTaskReorder}
            onReorderTaskToPosition={handleReorderTaskToPosition}
            onAddTask={handleQuickAddTask}
            onQuickAddCommitment={handleQuickAddCommitment}
            onSuggestionAccept={handleSuggestionAccept}
            onSuggestionEdit={handleSuggestionEdit}
            onSuggestionDismiss={handleSuggestionDismiss}
            onSuggestionReorder={handleSuggestionReorder}
            onSuggestionDropToSection={handleSuggestionDropToSection}
            focusedTaskId={isNavigating ? focusedTaskId : null}
            onNavigateToCalendar={() => setActiveView('calendar')}
            statsOrder={statsOrder}
            onRemoveStat={(id) => setStatsOrder(prev => prev.filter(s => s !== id))}
            onClearAiPlaced={handleClearAiPlaced}
            detailPanelTask={detailPanelTask}
            onDetailPanelClose={closeDetailPanel}
            onDetailPanelUpdate={handleTaskUpdate}
            onDetailPanelOpenTask={(t) => handleOpenDetailPanel(t)}
            onDetailPanelComplete={handleTaskComplete}
            onDetailPanelDelete={(id) => deleteTaskMutation.mutate(id)}
            onDismissUnscored={handleDismissUnscored}
            initialAwaitingTaskId={deepLinkAwaitingId}
          />
        )}
      </main>

      {/* Morning Recap Modal */}
      <MorningRecap
        tasks={tasks}
        suggestions={suggestions}
        onViewTasks={() => setActiveView('dashboard')}
        onViewSuggestions={() => setActiveView('suggestions')}
        visible={showRecap}
        onDismiss={() => {
          setShowRecap(false);
        }}
      />

      {/* Add Task Modal */}
      <AddTaskModal
        open={showAddModal}
        onClose={() => setShowAddModal(false)}
        onAdd={handleAddTask}
      />

      {/* Reorder wheel for "Add & place…" — drop the just-created task at an agenda # */}
      {placing && (
        <ReorderWheel
          agenda={placing.agenda}
          taskTitle={placing.title}
          onConfirm={async (position) => {
            await setAgendaPositionMutation.mutateAsync({ id: placing.id, position });
            setPlacing(null);
          }}
          onCancel={() => setPlacing(null)}
        />
      )}

      {/* CSV Import Modal */}
      <ImportCsvModal
        open={showImportModal}
        onClose={() => setShowImportModal(false)}
      />

      {/* Focus Mode - Full screen timer */}
      <FocusMode
        task={focusModeTask}
        onClose={() => setFocusModeTaskId(null)}
        onComplete={handleTaskComplete}
        onUpdate={handleTaskUpdate}
      />

      {/* AI Chat Sidebar */}
      <ChatSidebar isOpen={chatOpen} onClose={() => setChatOpen(false)} />
      <ChatToggleButton isOpen={chatOpen} onClick={() => setChatOpen((o) => !o)} />
    </div>
  );
};

export default Index;
