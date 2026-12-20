import { useState, useCallback, useRef, useMemo, useEffect } from 'react';
import { cn } from '@/lib/utils';
import { Task, Priority, SubTask } from '@/types/task';
import { 
  Clock, GripVertical, ChevronLeft, ChevronRight,
  Video, Users, Phone, MapPin, Zap, Search, Group, X
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { format, addDays, startOfWeek, isSameDay } from 'date-fns';
import { motion, AnimatePresence } from 'framer-motion';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';

import { CalendarMeeting } from '@/data/mockMeetings';
import { getPriorityColor, getPriorityLabel } from '@/lib/priorityColor';
import { useMeetings } from '@/hooks/useApi';
import type { BackendCalendarEvent } from '@/lib/api';

function backendEventToMeeting(event: BackendCalendarEvent, weekStart: Date): CalendarMeeting | null {
  const start = new Date(event.start);
  const end = new Date(event.end);
  const dayDiff = Math.round((start.getTime() - weekStart.getTime()) / (1000 * 60 * 60 * 24));
  if (dayDiff < 0 || dayDiff > 4) return null; // outside Mon-Fri
  return {
    id: event.id,
    title: event.title,
    startHour: start.getHours() + start.getMinutes() / 60,
    durationHours: Math.max(0.25, (end.getTime() - start.getTime()) / (1000 * 60 * 60)),
    color: event.type === 'video'
      ? 'bg-sky-500/20 border-l-sky-500'
      : event.type === 'in-person'
      ? 'bg-emerald-500/20 border-l-emerald-500'
      : 'bg-violet-500/20 border-l-violet-500',
    type: event.type,
    attendees: event.attendees,
    location: event.location ?? undefined,
    day: dayDiff,
  };
}


interface CalendarTimeBlock {
  id: string;
  taskId: string;
  title: string;
  startHour: number;
  durationHours: number;
  priority: Priority;
  day: number;
  isGroup?: boolean;
  childTasks?: Task[];
}

interface CalendarPlannerProps {
  tasks: Task[];
  onTaskUpdate?: (task: Task) => void;
}

interface DragState {
  task: Task;
  pointerX: number;
  pointerY: number;
  originX: number;
  originY: number;
  started: boolean;
}

// ── Constants ──────────────────────────────────────────
const HOUR_HEIGHT = 64;
const START_HOUR = 7;
const END_HOUR = 20;
const HOURS = Array.from({ length: END_HOUR - START_HOUR }, (_, i) => START_HOUR + i);
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'];
const DRAG_THRESHOLD = 5;

const getPriorityStyles = (priority: Priority) => {
  const colorHsl = getPriorityColor(priority);
  return {
    bg: `bg-[hsl(${colorHsl}_/_0.15)]`,
    border: `border-l-[hsl(${colorHsl})]`,
    text: `text-[hsl(${colorHsl})]`,
  };
};

// Meetings imported from shared data

// ── Helpers ────────────────────────────────────────────
const formatHour = (h: number) => {
  const hour = Math.floor(h);
  const min = Math.round((h - hour) * 60);
  const ampm = hour >= 12 ? 'PM' : 'AM';
  const h12 = hour > 12 ? hour - 12 : hour === 0 ? 12 : hour;
  return `${h12}:${min.toString().padStart(2, '0')} ${ampm}`;
};

const TypeIcon = ({ type }: { type: CalendarMeeting['type'] }) => {
  if (type === 'video') return <Video className="w-3 h-3" />;
  if (type === 'phone') return <Phone className="w-3 h-3" />;
  return <MapPin className="w-3 h-3" />;
};

// Determine the highest priority from a set of tasks
const getHighestPriority = (tasks: Task[]): Priority => {
  return tasks.reduce((max, t) => Math.max(max, t.priority), 0);
};

// ── Component ──────────────────────────────────────────
export function CalendarPlanner({ tasks: initialTasks, onTaskUpdate }: CalendarPlannerProps) {
  const [tasks, setTasks] = useState<Task[]>(initialTasks);
  // Group blocks are purely local (virtual grouped tasks, not in backend)
  const [groupBlocks, setGroupBlocks] = useState<CalendarTimeBlock[]>([]);
  const [currentWeekStart, setCurrentWeekStart] = useState(() => startOfWeek(new Date(), { weekStartsOn: 1 }));
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(new Set());
  const [, setExpandedGroupIds] = useState<Set<string>>(new Set());

  // Pointer-based drag state
  const [dragState, setDragState] = useState<DragState | null>(null);
  const [dropTarget, setDropTarget] = useState<{ day: number; hour: number } | null>(null);
  const calendarRef = useRef<HTMLDivElement>(null);
  const dayColumnRefs = useRef<(HTMLDivElement | null)[]>([]);

  // Sync tasks from props
  useEffect(() => {
    setTasks(initialTasks);
  }, [initialTasks]);

  // Derive placed blocks from tasks that have scheduledTime within the current week
  const scheduledBlocks = useMemo((): CalendarTimeBlock[] => {
    return tasks
      .filter(t => t.scheduledTime && t.status !== 'completed')
      .flatMap(t => {
        const { date, startHour, durationMinutes } = t.scheduledTime!;
        const dayDiff = Math.round((new Date(date).getTime() - currentWeekStart.getTime()) / (1000 * 60 * 60 * 24));
        if (dayDiff < 0 || dayDiff > 4) return [];
        return [{
          id: `block-${t.id}`,
          taskId: t.id,
          title: t.title,
          startHour,
          durationHours: Math.max(0.25, durationMinutes / 60),
          priority: t.priority,
          day: dayDiff,
          isGroup: false,
        }] as CalendarTimeBlock[];
      });
  }, [tasks, currentWeekStart]);

  // Combined: real task blocks + local group blocks
  const timeBlocks = useMemo(() => [...scheduledBlocks, ...groupBlocks], [scheduledBlocks, groupBlocks]);

  const weekStartIso = currentWeekStart.toISOString().split('T')[0];
  const { data: rawMeetings = [] } = useMeetings(weekStartIso);
  const meetings = useMemo(
    () => rawMeetings.flatMap(e => {
      const m = backendEventToMeeting(e, currentWeekStart);
      return m ? [m] : [];
    }),
    [rawMeetings, currentWeekStart]
  );

  const sortedTasks = [...tasks]
    .filter(t => t.status !== 'completed')
    .sort((a, b) => {
      if (a.priority !== b.priority) return b.priority - a.priority;
      return (a.estimatedMinutes || 30) - (b.estimatedMinutes || 30);
    });

  // A task is "placed" if it has scheduledTime anywhere (not just current week),
  // or if it's in a local group block.
  const placedTaskIds = new Set([
    ...tasks.filter(t => t.scheduledTime).map(t => t.id),
    ...groupBlocks.map(b => b.taskId),
  ]);
  const unplacedTasks = sortedTasks.filter(t => !placedTaskIds.has(t.id));

  const filteredUnplacedTasks = useMemo(() => {
    if (!searchQuery.trim()) return unplacedTasks;
    const q = searchQuery.toLowerCase();
    return unplacedTasks.filter(t => t.title.toLowerCase().includes(q));
  }, [unplacedTasks, searchQuery]);

  const totalUnplacedMinutes = useMemo(() =>
    unplacedTasks.reduce((sum, t) => sum + (t.estimatedMinutes || 0), 0),
    [unplacedTasks]
  );

  const weekDates = DAYS.map((_, i) => addDays(currentWeekStart, i));
  const today = new Date();

  // ── Multi-select ─────────────────────────────────────
  const handleTaskClick = useCallback((e: React.MouseEvent, taskId: string) => {
    if (e.shiftKey || e.metaKey || e.ctrlKey) {
      e.preventDefault();
      setSelectedTaskIds(prev => {
        const next = new Set(prev);
        if (next.has(taskId)) {
          next.delete(taskId);
        } else {
          next.add(taskId);
        }
        return next;
      });
    }
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedTaskIds(new Set());
  }, []);

  // ── Group Tasks ──────────────────────────────────────
  const groupSelectedTasks = useCallback(() => {
    if (selectedTaskIds.size < 2) return;

    const selectedTasks = tasks.filter(t => selectedTaskIds.has(t.id));
    const totalMinutes = selectedTasks.reduce((sum, t) => sum + (t.estimatedMinutes || 30), 0);
    const highestPriority = getHighestPriority(selectedTasks);

    // Create subtasks from selected tasks
    const newSubtasks: SubTask[] = selectedTasks.map(t => ({
      id: t.id,
      title: t.title,
      completed: false,
    }));

    // Create the grouped task
    const groupedTask: Task = {
      id: `group-${Date.now()}`,
      title: `${selectedTasks.length} grouped tasks`,
      description: selectedTasks.map(t => t.title).join(' • '),
      priority: highestPriority,
      status: selectedTasks[0].status,
      estimatedMinutes: totalMinutes,
      createdAt: new Date(),
      subtasks: newSubtasks,
      contextReasoning: `Grouped ${selectedTasks.length} tasks for batch scheduling. Total estimated time: ${totalMinutes}m.`,
    };

    // Remove selected tasks and add grouped task
    setTasks(prev => [
      groupedTask,
      ...prev.filter(t => !selectedTaskIds.has(t.id)),
    ]);

    setSelectedTaskIds(new Set());
    toast.success(`Grouped ${selectedTasks.length} tasks into one block (${totalMinutes}m)`, {
      description: `Use ⌘Z to undo`,
    });
  }, [selectedTaskIds, tasks]);

  // ── Keyboard shortcut: ⌘+G / Ctrl+G ─────────────────
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // ⌘+G or Ctrl+G to group
      if ((e.metaKey || e.ctrlKey) && e.key === 'g') {
        if (selectedTaskIds.size >= 2) {
          e.preventDefault();
          groupSelectedTasks();
        }
      }
      // Escape to clear selection
      if (e.key === 'Escape') {
        setSelectedTaskIds(new Set());
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [selectedTaskIds, groupSelectedTasks]);

  // ── Toggle group expansion in calendar ───────────────
  const toggleGroupExpand = useCallback((blockId: string) => {
    setExpandedGroupIds(prev => {
      const next = new Set(prev);
      if (next.has(blockId)) next.delete(blockId);
      else next.add(blockId);
      return next;
    });
  }, []);

  // ── Pointer-based Drag ───────────────────────────────
  const handlePointerDown = useCallback((e: React.PointerEvent, task: Task) => {
    if (e.button !== 0) return;
    // If shift/ctrl/meta held, treat as selection not drag
    if (e.shiftKey || e.metaKey || e.ctrlKey) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    setDragState({
      task,
      pointerX: e.clientX,
      pointerY: e.clientY,
      originX: e.clientX,
      originY: e.clientY,
      started: false,
    });
  }, []);

  const computeDropTarget = useCallback((clientX: number, clientY: number): { day: number; hour: number } | null => {
    if (!calendarRef.current) return null;
    for (let dayIdx = 0; dayIdx < DAYS.length; dayIdx++) {
      const col = dayColumnRefs.current[dayIdx];
      if (!col) continue;
      const rect = col.getBoundingClientRect();
      if (clientX >= rect.left && clientX <= rect.right) {
        const scrollTop = calendarRef.current.scrollTop;
        const calRect = calendarRef.current.getBoundingClientRect();
        const relY = clientY - calRect.top + scrollTop;
        const rawHour = START_HOUR + relY / HOUR_HEIGHT;
        const snapped = Math.round(rawHour * 4) / 4;
        const clamped = Math.max(START_HOUR, Math.min(END_HOUR - 0.25, snapped));
        return { day: dayIdx, hour: clamped };
      }
    }
    return null;
  }, []);

  const scheduleTask = useCallback((task: Task, day: number, hour: number) => {
    const durationHours = Math.max(0.25, (task.estimatedMinutes || 30) / 60);
    const isGroup = task.id.startsWith('group-');
    if (isGroup) {
      setGroupBlocks(prev => [...prev, {
        id: `block-${Date.now()}`,
        taskId: task.id,
        title: task.title,
        startHour: hour,
        durationHours,
        priority: task.priority,
        day,
        isGroup: true,
      }]);
    } else {
      const weekDate = addDays(currentWeekStart, day);
      onTaskUpdate?.({
        ...task,
        scheduledTime: {
          date: weekDate,
          startHour: hour,
          durationMinutes: Math.round(durationHours * 60),
        },
        status: 'scheduled',
      });
    }
  }, [currentWeekStart, onTaskUpdate]);

  // Global pointer listeners when dragging
  useEffect(() => {
    if (!dragState) return;
    const onMove = (e: PointerEvent) => {
      const dx = e.clientX - dragState.originX;
      const dy = e.clientY - dragState.originY;
      const dist = Math.sqrt(dx * dx + dy * dy);
      const started = dragState.started || dist > DRAG_THRESHOLD;
      setDragState(prev => prev ? { ...prev, pointerX: e.clientX, pointerY: e.clientY, started } : null);
      if (started) {
        const target = computeDropTarget(e.clientX, e.clientY);
        setDropTarget(target);
        if (calendarRef.current) {
          const rect = calendarRef.current.getBoundingClientRect();
          const edgeZone = 40;
          if (e.clientY < rect.top + edgeZone) calendarRef.current.scrollTop -= 8;
          else if (e.clientY > rect.bottom - edgeZone) calendarRef.current.scrollTop += 8;
        }
      }
    };
    const onUp = () => {
      setDragState(prev => {
        if (prev?.started) {
          setDropTarget(currentDrop => {
            if (currentDrop) {
              const durationHours = Math.max(0.25, (prev.task.estimatedMinutes || 30) / 60);
              const alreadyPlaced = timeBlocks.some(b => b.day === currentDrop.day &&
                currentDrop.hour < b.startHour + b.durationHours &&
                currentDrop.hour + durationHours > b.startHour);
              const meetingOverlap = meetings.filter(m => m.day === currentDrop.day).some(item => {
                const itemEnd = item.startHour + item.durationHours;
                const newEnd = currentDrop.hour + durationHours;
                return currentDrop.hour < itemEnd && newEnd > item.startHour;
              });
              if (!alreadyPlaced && !meetingOverlap) {
                scheduleTask(prev.task, currentDrop.day, currentDrop.hour);
              }
            }
            return null;
          });
        }
        return null;
      });
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    return () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
  }, [dragState?.originX, dragState?.originY, dragState?.started, computeDropTarget, timeBlocks, meetings, scheduleTask]);

  const handleRemoveBlock = useCallback((blockId: string, taskId: string) => {
    // Group block — local only
    if (groupBlocks.some(b => b.id === blockId)) {
      setGroupBlocks(prev => prev.filter(b => b.id !== blockId));
      return;
    }
    // Real task block — unschedule via parent
    const task = tasks.find(t => t.id === taskId);
    if (task) {
      onTaskUpdate?.({ ...task, scheduledTime: undefined, status: 'not-categorized' });
    }
  }, [groupBlocks, tasks, onTaskUpdate]);

  const isDragging = dragState?.started ?? false;
  const selectedCount = selectedTaskIds.size;
  const selectedTotalMinutes = useMemo(() => {
    return tasks.filter(t => selectedTaskIds.has(t.id)).reduce((sum, t) => sum + (t.estimatedMinutes || 30), 0);
  }, [tasks, selectedTaskIds]);

  // ── Render ───────────────────────────────────────────
  return (
    <div className="flex h-[calc(100vh-4rem)] overflow-hidden select-none">
      {/* ── Calendar Grid ────────────────────────── */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Week Navigation */}
        <div className="flex items-center justify-between px-6 py-3 border-b border-border bg-card/50 backdrop-blur-sm shrink-0">
          <div className="flex items-center gap-3">
            <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => setCurrentWeekStart(prev => addDays(prev, -7))}>
              <ChevronLeft className="w-4 h-4" />
            </Button>
            <h2 className="text-base font-semibold text-foreground">
              {format(currentWeekStart, 'MMMM d')} – {format(addDays(currentWeekStart, 4), 'd, yyyy')}
            </h2>
            <Button variant="ghost" size="icon" className="h-8 w-8" onClick={() => setCurrentWeekStart(prev => addDays(prev, 7))}>
              <ChevronRight className="w-4 h-4" />
            </Button>
          </div>
          <Button variant="outline" size="sm" onClick={() => setCurrentWeekStart(startOfWeek(new Date(), { weekStartsOn: 1 }))}>
            Today
          </Button>
        </div>

        {/* Day Headers */}
        <div className="grid grid-cols-[60px_repeat(5,1fr)] border-b border-border bg-card/30 shrink-0">
          <div className="border-r border-border" />
          {DAYS.map((day, i) => {
            const date = weekDates[i];
            const isToday = isSameDay(date, today);
            return (
              <div key={day} className={cn(
                'px-3 py-2 text-center border-r border-border last:border-r-0',
                isToday && 'bg-accent/5'
              )}>
                <span className="text-xs text-muted-foreground uppercase tracking-wider">{day}</span>
                <div className={cn(
                  'text-lg font-semibold mt-0.5',
                  isToday ? 'text-accent' : 'text-foreground'
                )}>
                  {format(date, 'd')}
                </div>
              </div>
            );
          })}
        </div>

        {/* Calendar Body */}
        <div
          ref={calendarRef}
          className={cn(
            'flex-1 overflow-y-auto overflow-x-hidden',
            isDragging && 'cursor-grabbing'
          )}
        >
          <div className="grid grid-cols-[60px_repeat(5,1fr)] relative" style={{ height: HOURS.length * HOUR_HEIGHT }}>
            {/* Time Labels */}
            <div className="border-r border-border relative">
              {HOURS.map(hour => (
                <div key={hour} className="absolute w-full pr-2 text-right" style={{ top: (hour - START_HOUR) * HOUR_HEIGHT - 8 }}>
                  <span className="text-[11px] text-muted-foreground tabular-nums">{formatHour(hour)}</span>
                </div>
              ))}
            </div>

            {/* Day Columns */}
            {DAYS.map((_, dayIdx) => {
              const isToday = isSameDay(weekDates[dayIdx], today);
              const dayMeetings = meetings.filter(m => m.day === dayIdx);
              const dayBlocks = timeBlocks.filter(b => b.day === dayIdx);
              const isHoveredDay = isDragging && dropTarget?.day === dayIdx;

              const colHeight = HOURS.length * HOUR_HEIGHT;

              return (
                <div
                  key={dayIdx}
                  ref={el => { dayColumnRefs.current[dayIdx] = el; }}
                  className={cn(
                    'relative border-r border-border last:border-r-0 transition-colors duration-150 overflow-hidden',
                    isToday && 'bg-accent/[0.03]',
                    isHoveredDay && 'bg-accent/[0.06]',
                  )}
                  style={{ height: colHeight }}
                >
                  {/* Hour grid lines */}
                  {HOURS.map(hour => (
                    <div key={hour} className="absolute w-full border-t border-border/50" style={{ top: (hour - START_HOUR) * HOUR_HEIGHT }} />
                  ))}
                  {HOURS.map(hour => (
                    <div key={`${hour}-half`} className="absolute w-full border-t border-border/20" style={{ top: (hour - START_HOUR) * HOUR_HEIGHT + HOUR_HEIGHT / 2 }} />
                  ))}

                  {/* Current time indicator */}
                  {isToday && (() => {
                    const now = new Date();
                    const currentHour = now.getHours() + now.getMinutes() / 60;
                    if (currentHour >= START_HOUR && currentHour <= END_HOUR) {
                      return (
                        <div className="absolute left-0 right-0 z-30 pointer-events-none" style={{ top: (currentHour - START_HOUR) * HOUR_HEIGHT }}>
                          <div className="flex items-center">
                            <div className="w-2.5 h-2.5 rounded-full bg-destructive -ml-1" />
                            <div className="flex-1 h-0.5 bg-destructive" />
                          </div>
                        </div>
                      );
                    }
                    return null;
                  })()}

                  {/* Meetings */}
                  {dayMeetings.map(meeting => {
                    const rawTop = (meeting.startHour - START_HOUR) * HOUR_HEIGHT;
                    const rawHeight = Math.max(28, Math.max(0.25, meeting.durationHours) * HOUR_HEIGHT);
                    // Clamp to visible range
                    const clampedTop = Math.max(0, rawTop);
                    const clampedHeight = Math.min(rawHeight - (clampedTop - rawTop), colHeight - clampedTop);
                    if (clampedTop >= colHeight || clampedHeight <= 0) return null;
                    return (
                    <div
                      key={meeting.id}
                      className={cn(
                        'absolute left-1 right-1 rounded-lg border-l-3 px-2 py-1.5 overflow-hidden cursor-default z-10',
                        'transition-shadow hover:shadow-md',
                        meeting.color
                      )}
                      style={{
                        top: clampedTop + 1,
                        height: clampedHeight - 2,
                        borderLeftWidth: '3px',
                      }}
                    >
                      <div className="flex items-start gap-1 h-full">
                        {clampedHeight >= 24 && <TypeIcon type={meeting.type} />}
                        <div className="min-w-0 flex-1">
                          <p className="text-xs font-semibold text-foreground truncate leading-tight">{meeting.title}</p>
                          {clampedHeight >= 42 && (
                            <p className="text-[10px] text-muted-foreground truncate mt-0.5">
                              {formatHour(meeting.startHour)} – {formatHour(meeting.startHour + meeting.durationHours)}
                            </p>
                          )}
                          {clampedHeight >= 60 && meeting.attendees && meeting.attendees.length > 0 && (
                            <div className="flex items-center gap-1 mt-1">
                              <Users className="w-2.5 h-2.5 text-muted-foreground" />
                              <span className="text-[10px] text-muted-foreground truncate">{meeting.attendees.join(', ')}</span>
                            </div>
                          )}
                          {clampedHeight >= 76 && meeting.location && (
                            <div className="flex items-center gap-1 mt-0.5">
                              <MapPin className="w-2.5 h-2.5 text-muted-foreground" />
                              <span className="text-[10px] text-muted-foreground truncate">{meeting.location}</span>
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                    );
                  })}

                  {/* Placed task time blocks */}
                  {dayBlocks.filter(b => (b.startHour - START_HOUR) * HOUR_HEIGHT < colHeight && b.startHour < END_HOUR).map(block => {
                    const colors = getPriorityStyles(block.priority);
                    const isGroupBlock = block.isGroup;
                    const rawBlockTop = (block.startHour - START_HOUR) * HOUR_HEIGHT;
                    const rawBlockHeight = Math.max(28, block.durationHours * HOUR_HEIGHT);
                    const clampedBlockTop = Math.max(0, rawBlockTop);
                    const clampedBlockHeight = Math.min(rawBlockHeight - (clampedBlockTop - rawBlockTop), colHeight - clampedBlockTop);
                    const blockHeight = Math.max(28, clampedBlockHeight - 2);

                    return (
                      <motion.div
                        key={block.id}
                        initial={{ opacity: 0, scale: 0.9 }}
                        animate={{ opacity: 1, scale: 1 }}
                        className={cn(
                          'absolute left-1 right-1 rounded-lg border-l-4 px-2 py-1.5 overflow-hidden cursor-default z-10 group/block',
                          colors.bg, colors.border,
                          isGroupBlock && 'ring-1 ring-accent/20'
                        )}
                        style={{ top: clampedBlockTop + 1, height: blockHeight }}
                      >
                        <div className="flex items-start justify-between gap-1">
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-1">
                              {isGroupBlock && (
                                <button onClick={() => toggleGroupExpand(block.id)} className="shrink-0">
                                  <Group className="w-3 h-3 text-accent" />
                                </button>
                              )}
                              <p className={cn('text-xs font-semibold truncate leading-tight', colors.text)}>{block.title}</p>
                            </div>
                            {blockHeight >= 42 && (
                            <p className="text-[10px] text-muted-foreground mt-0.5">
                              {formatHour(block.startHour)} – {formatHour(block.startHour + block.durationHours)}
                            </p>
                            )}
                            {/* Show subtasks for group blocks if tall enough */}
                            {isGroupBlock && block.durationHours >= 1 && (
                              <div className="mt-1 space-y-0.5">
                                {(() => {
                                  const groupTask = tasks.find(t => t.id === block.taskId);
                                  if (!groupTask) return null;
                                  const visibleSubs = groupTask.subtasks.slice(0, Math.floor(block.durationHours * 2));
                                  return visibleSubs.map(sub => (
                                    <div key={sub.id} className="flex items-center gap-1">
                                      <div className="w-1 h-1 rounded-full bg-muted-foreground/40 shrink-0" />
                                      <span className="text-[9px] text-muted-foreground truncate">{sub.title}</span>
                                    </div>
                                  ));
                                })()}
                              </div>
                            )}
                          </div>
                          <button
                            onClick={() => handleRemoveBlock(block.id, block.taskId)}
                            className="opacity-0 group-hover/block:opacity-100 text-muted-foreground hover:text-destructive transition-all p-0.5 -mr-1 -mt-0.5"
                          >
                            <span className="text-xs">✕</span>
                          </button>
                        </div>
                      </motion.div>
                    );
                  })}

                  {/* Drop preview ghost — shows start & end time */}
                  <AnimatePresence>
                    {isDragging && dropTarget?.day === dayIdx && dragState && (() => {
                      const durationHours = Math.max(0.25, (dragState.task.estimatedMinutes || 30) / 60);
                      const endHour = dropTarget.hour + durationHours;
                      const blockHeight = durationHours * HOUR_HEIGHT - 2;
                      return (
                        <motion.div
                          initial={{ opacity: 0, scale: 0.95 }}
                          animate={{ opacity: 1, scale: 1 }}
                          exit={{ opacity: 0, scale: 0.95 }}
                          transition={{ duration: 0.1 }}
                          className="absolute left-1 right-1 rounded-xl border-2 border-accent bg-accent/10 z-20 pointer-events-none backdrop-blur-[2px] overflow-hidden"
                          style={{
                            top: (dropTarget.hour - START_HOUR) * HOUR_HEIGHT + 1,
                            height: blockHeight,
                          }}
                        >
                          {/* Top time label */}
                          <div className="absolute top-0 left-0 right-0 flex items-center justify-center">
                            <span className="px-2 py-0.5 text-[11px] font-bold text-accent bg-accent/15 rounded-b-lg tabular-nums">
                              {formatHour(dropTarget.hour)}
                            </span>
                          </div>

                          {/* Center content */}
                          <div className="absolute inset-0 flex flex-col items-center justify-center">
                            <span className="text-xs font-semibold text-accent truncate max-w-[90%] px-2">
                              {dragState.task.title}
                            </span>
                            <span className="text-[11px] text-accent/60 font-medium mt-0.5">
                              {dragState.task.estimatedMinutes || 30} min
                            </span>
                          </div>

                          {/* Bottom time label */}
                          <div className="absolute bottom-0 left-0 right-0 flex items-center justify-center">
                            <span className="px-2 py-0.5 text-[11px] font-bold text-accent bg-accent/15 rounded-t-lg tabular-nums">
                              {formatHour(endHour)}
                            </span>
                          </div>

                          {/* Dashed center line */}
                          <div className="absolute left-2 right-2 top-1/2 border-t border-dashed border-accent/30" />
                        </motion.div>
                      );
                    })()}
                  </AnimatePresence>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* ── Right Sidebar: Task Queue ───────────── */}
      <div className="w-64 border-l border-border bg-card/30 flex flex-col shrink-0">
        {/* Header */}
        <div className="px-3 pt-3 pb-2.5 border-b border-border/60 space-y-2">
          <div className="relative">
            <Search className="absolute left-2 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-muted-foreground/60" />
            <input
              type="text"
              placeholder="Search tasks…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full h-7 pl-7 pr-2 text-xs bg-background/60 border border-border/40 rounded-lg text-foreground placeholder:text-muted-foreground/50 focus:outline-none focus:ring-1 focus:ring-accent/30 transition-all"
            />
          </div>
          <div className="flex items-center gap-1.5">
            <div className="flex-1 text-center py-1.5 rounded-md bg-secondary/30">
              <span className="text-sm font-bold text-foreground tabular-nums">{unplacedTasks.length}</span>
              <span className="text-[10px] text-muted-foreground/70 ml-1">tasks</span>
            </div>
            <div className="w-px h-5 bg-border/40" />
            <div className="flex-1 text-center py-1.5 rounded-md bg-secondary/30">
              <span className="text-sm font-bold text-foreground tabular-nums">
                {Math.floor(totalUnplacedMinutes / 60) > 0
                  ? `${Math.floor(totalUnplacedMinutes / 60)}h${totalUnplacedMinutes % 60 > 0 ? ` ${totalUnplacedMinutes % 60}m` : ''}`
                  : `${totalUnplacedMinutes}m`}
              </span>
              <span className="text-[10px] text-muted-foreground/70 ml-1">queued</span>
            </div>
          </div>
        </div>

        {/* Selection hint */}
        <AnimatePresence>
          {selectedCount === 0 && (
            <motion.div 
              initial={{ opacity: 0, height: 0 }} 
              animate={{ opacity: 1, height: 'auto' }} 
              exit={{ opacity: 0, height: 0 }}
              className="px-3 py-1.5 border-b border-border/30"
            >
              <p className="text-[10px] text-muted-foreground/50 text-center">
                ⇧ Click to select · ⌘G to group
              </p>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Selection action bar */}
        <AnimatePresence>
          {selectedCount >= 2 && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              className="px-2 py-2 border-b border-accent/30 bg-accent/5"
            >
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold text-accent">
                  {selectedCount} selected · {selectedTotalMinutes}m
                </span>
                <button onClick={clearSelection} className="text-muted-foreground hover:text-foreground transition-colors">
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              <Button
                size="sm"
                className="w-full h-7 text-xs gap-1.5"
                onClick={groupSelectedTasks}
              >
                <Group className="w-3.5 h-3.5" />
                Group Tasks
                <kbd className="ml-auto text-[9px] opacity-60 bg-primary-foreground/20 px-1 rounded">⌘G</kbd>
              </Button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Task List */}
        <div className="flex-1 overflow-y-auto px-2 py-2 space-y-1">
          <AnimatePresence>
            {filteredUnplacedTasks.length === 0 ? (
              <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="text-center py-8">
                <Zap className="w-5 h-5 text-accent/25 mx-auto mb-1.5" />
                <p className="text-[11px] text-muted-foreground/60">{searchQuery ? 'No matches' : 'All tasks scheduled'}</p>
              </motion.div>
            ) : (
              filteredUnplacedTasks.map(task => {
                const isBeingDragged = dragState?.started && dragState.task.id === task.id;
                const isSelected = selectedTaskIds.has(task.id);
                const isGroupTask = task.id.startsWith('group-');
                  return (
                    <Tooltip key={task.id} delayDuration={300}>
                      <TooltipTrigger asChild>
                        <div className="relative">
                          <motion.div
                            layout
                            initial={{ opacity: 0, y: 4 }}
                            animate={{ opacity: isBeingDragged ? 0.25 : 1, y: 0, scale: isBeingDragged ? 0.97 : 1 }}
                            exit={{ opacity: 0, height: 0, marginBottom: 0 }}
                            transition={{ duration: 0.15 }}
                            onPointerDown={(e) => handlePointerDown(e, task)}
                            onClick={(e) => handleTaskClick(e, task.id)}
                            className={cn(
                              'rounded-lg border border-border pl-3 pr-2.5 py-2.5 touch-none overflow-hidden',
                              'hover:scale-[1.01] transition-all group cursor-grab active:cursor-grabbing',
                              isSelected && 'ring-2 ring-accent bg-accent/10',
                              isGroupTask && 'border-dashed',
                            )}
                            style={{
                              background: `linear-gradient(to right, hsl(${getPriorityColor(task.priority)} / 0.2) 0%, hsl(var(--card)) 6%)`,
                              boxShadow: '0 1px 3px hsl(var(--shadow-neumorphic-dark) / 0.5)',
                            }}
                            whileHover={{
                              y: -2,
                              boxShadow: '0 4px 10px hsl(var(--shadow-neumorphic-dark) / 0.6)',
                            }}
                          >
                            <div className="flex items-start gap-2">
                              {isSelected ? (
                                <div className="w-4 h-4 rounded bg-accent flex items-center justify-center shrink-0 mt-0.5">
                                  <span className="text-[9px] text-primary-foreground font-bold">✓</span>
                                </div>
                              ) : (
                                <GripVertical className="w-3.5 h-3.5 text-muted-foreground/25 group-hover:text-muted-foreground/50 shrink-0 mt-0.5 transition-colors" />
                              )}
                              <div className="flex-1 min-w-0">
                                <p className="text-xs font-semibold text-foreground leading-snug line-clamp-2">
                                  {isGroupTask && <Group className="w-3 h-3 inline mr-1 text-accent" />}
                                  {task.title}
                                </p>
                                {isGroupTask && task.subtasks.length > 0 && (
                                  <p className="text-[10px] text-muted-foreground/60 truncate mt-0.5">
                                    {task.subtasks.length} tasks combined
                                  </p>
                                )}
                              </div>
                            </div>
                            <div className="flex items-center justify-end mt-1.5 ml-5.5">
                              <span className="flex items-center gap-1 text-[11px] text-muted-foreground/70 tabular-nums font-medium shrink-0">
                                <Clock className="w-3 h-3" />
                                {task.estimatedMinutes || 30}m
                              </span>
                            </div>
                          </motion.div>
                        </div>
                      </TooltipTrigger>
                      <TooltipContent side="left" sideOffset={8} className="max-w-[220px] p-2.5 z-[100]">
                        <p className="text-xs font-semibold text-popover-foreground leading-snug">{task.title}</p>
                        <div className="flex items-center gap-2 mt-1.5">
                          <span
                            className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md"
                            style={{
                              backgroundColor: `hsl(${getPriorityColor(task.priority)} / 0.15)`,
                              color: `hsl(${getPriorityColor(task.priority)})`,
                            }}
                          >
                            {getPriorityLabel(task.priority)}
                          </span>
                          {task.estimatedMinutes && (
                            <span className="text-[10px] text-muted-foreground">{task.estimatedMinutes}m</span>
                          )}
                        </div>
                      </TooltipContent>
                    </Tooltip>
                );
              })
            )}
          </AnimatePresence>
        </div>

        {/* Footer progress */}
        <div className="px-3 py-2 border-t border-border/50">
          <div className="flex justify-between text-[10px] text-muted-foreground/60 mb-1.5">
            <span>{timeBlocks.length} scheduled</span>
            <span>{unplacedTasks.length} remaining</span>
          </div>
          <div className="w-full h-1 rounded-full bg-secondary/50 overflow-hidden">
            <motion.div
              className="h-full rounded-full bg-accent"
              initial={{ width: 0 }}
              animate={{ width: `${sortedTasks.length ? (timeBlocks.length / sortedTasks.length) * 100 : 0}%` }}
              transition={{ duration: 0.5, ease: 'easeOut' }}
            />
          </div>
        </div>
      </div>

      {/* ── Floating Drag Overlay (Portal) ───────── */}
      {isDragging && dragState && createPortal(
        <div
          className="fixed pointer-events-none z-[9999]"
          style={{
            left: dragState.pointerX - 100,
            top: dragState.pointerY - 20,
          }}
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.8, rotate: -2 }}
            animate={{ opacity: 1, scale: 1.05, rotate: -1 }}
            className={cn(
              'w-[180px] rounded-lg border-l-[3px] px-2.5 py-2 bg-card/95 backdrop-blur-md',
              'shadow-[0_8px_32px_hsl(var(--accent)/0.15),0_2px_8px_rgba(0,0,0,0.08)]',
              'border border-border/50',
              `border-l-[hsl(${getPriorityColor(dragState.task.priority)})]`,
            )}
          >
            <p className="text-xs font-semibold text-foreground truncate">{dragState.task.title}</p>
            <span className="flex items-center gap-0.5 text-[10px] text-muted-foreground mt-1">
              <Clock className="w-2.5 h-2.5" />
              {dragState.task.estimatedMinutes || 30}m
            </span>
          </motion.div>
        </div>,
        document.body
      )}
    </div>
  );
}
