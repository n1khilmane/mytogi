import { useState, useCallback, useMemo } from 'react';
import { Task } from '@/types/task';
import { getPriorityColor } from '@/lib/priorityColor';
import { CalendarMeeting } from '@/data/mockMeetings';
import { useMeetings } from '@/hooks/useApi';
import type { BackendCalendarEvent } from '@/lib/api';
import { cn } from '@/lib/utils';
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  CalendarDays,
  X,
  Video,
  Phone,
  MapPin,
  Users,
} from 'lucide-react';
import { format, addDays, subDays, isToday, isTomorrow, isYesterday, startOfWeek } from 'date-fns';
import { motion, AnimatePresence } from 'framer-motion';
import { Button } from '@/components/ui/button';
import { useDroppable } from '@dnd-kit/core';

const HOURS = Array.from({ length: 14 }, (_, i) => i + 7); // 7am to 8pm
const SLOT_HEIGHT = 64; // px per hour

// ── Meeting type theming ──────────────────────────────
const meetingTypeTheme: Record<CalendarMeeting['type'], { bg: string; border: string; icon: React.ElementType; label: string }> = {
  video: { bg: 'bg-sky-500/12', border: 'border-l-sky-500', icon: Video, label: 'Video' },
  phone: { bg: 'bg-violet-500/12', border: 'border-l-violet-500', icon: Phone, label: 'Phone' },
  'in-person': { bg: 'bg-emerald-500/12', border: 'border-l-emerald-500', icon: MapPin, label: 'In-person' },
};

// ── Droppable time slot ───────────────────────────────
function DroppableTimeSlot({
  hour,
  date,
  children,
}: {
  hour: number;
  date: Date;
  children?: React.ReactNode;
}) {
  const slotId = `schedule-slot-${date.toISOString().split('T')[0]}-${hour}`;
  const { setNodeRef, isOver } = useDroppable({
    id: slotId,
    data: { type: 'schedule-slot', hour, date },
  });

  return (
    <div
      ref={setNodeRef}
      className={cn(
        'relative border-t border-border/40 transition-colors duration-150',
        isOver && 'bg-accent/10 border-accent/30'
      )}
      style={{ height: SLOT_HEIGHT }}
    >
      <span className="absolute -top-2.5 left-0 text-[10px] font-medium text-muted-foreground tabular-nums leading-none select-none">
        {hour === 0 ? '12 AM' : hour < 12 ? `${hour} AM` : hour === 12 ? '12 PM' : `${hour - 12} PM`}
      </span>

      {isOver && (
        <div className="absolute inset-x-0 top-0 bottom-0 ml-12 mr-1 rounded-md border-2 border-dashed border-accent/40 flex items-center justify-center">
          <span className="text-[10px] text-accent font-medium">Drop to schedule</span>
        </div>
      )}

      <div className="ml-12 mr-1">{children}</div>
    </div>
  );
}

// ── Meeting chip ──────────────────────────────────────
function MeetingChip({ meeting }: { meeting: CalendarMeeting }) {
  const duration = meeting.durationHours * 60;
  const heightPx = Math.max(28, meeting.durationHours * SLOT_HEIGHT);
  const topPx = (meeting.startHour - Math.floor(meeting.startHour)) * SLOT_HEIGHT;
  const theme = meetingTypeTheme[meeting.type];
  const Icon = theme.icon;

  const formatTime = (h: number) => {
    const hour = Math.floor(h);
    const min = Math.round((h - hour) * 60);
    const ampm = hour >= 12 ? 'PM' : 'AM';
    const h12 = hour > 12 ? hour - 12 : hour === 0 ? 12 : hour;
    return `${h12}:${min.toString().padStart(2, '0')} ${ampm}`;
  };

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.95 }}
      animate={{ opacity: 1, scale: 1 }}
      className={cn(
        'absolute left-0 right-0 rounded-md px-2 py-1 cursor-default overflow-hidden',
        'border border-border/40 border-l-2',
        theme.bg,
        theme.border,
      )}
      style={{ height: heightPx, top: topPx + 2 }}
    >
      <div className="flex items-start gap-1.5 h-full min-w-0">
        <Icon className="w-3 h-3 mt-0.5 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-medium text-foreground truncate leading-tight">
            {meeting.title}
          </p>
          {heightPx > 36 && (
            <span className="text-[10px] text-muted-foreground leading-tight block mt-0.5">
              {formatTime(meeting.startHour)} · {duration}m
            </span>
          )}
          {heightPx > 52 && meeting.attendees && meeting.attendees.length > 0 && (
            <span className="text-[9px] text-muted-foreground/70 flex items-center gap-0.5 mt-0.5">
              <Users className="w-2.5 h-2.5" />
              {meeting.attendees.slice(0, 2).join(', ')}
              {meeting.attendees.length > 2 && ` +${meeting.attendees.length - 2}`}
            </span>
          )}
        </div>
      </div>
    </motion.div>
  );
}

// ── Scheduled task chip ───────────────────────────────
function ScheduledTaskChip({
  task,
  onRemove,
}: {
  task: Task;
  onRemove: (taskId: string) => void;
}) {
  const duration = task.scheduledTime?.durationMinutes || task.estimatedMinutes || 30;
  const heightPx = Math.max(28, (duration / 60) * SLOT_HEIGHT);

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.9 }}
      className={cn(
        'absolute left-0 right-0 rounded-md px-2 py-1 cursor-default group',
        'border border-border/60',
        'border-l-2'
      )}
      style={{
        height: heightPx,
        top: 2,
        backgroundColor: `hsl(${getPriorityColor(task.priority)} / 0.12)`,
        borderLeftColor: `hsl(${getPriorityColor(task.priority)})`,
      }}
    >
      <div className="flex items-start justify-between gap-1 h-full">
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-medium text-foreground truncate leading-tight">
            {task.title}
          </p>
          {heightPx > 36 && (
            <span className="text-[10px] text-muted-foreground flex items-center gap-0.5 mt-0.5">
              <Clock className="w-2.5 h-2.5" />
              {duration}m
            </span>
          )}
        </div>
        <button
          onClick={() => onRemove(task.id)}
          className="opacity-0 group-hover:opacity-100 p-0.5 rounded hover:bg-destructive/10 text-muted-foreground hover:text-destructive transition-all shrink-0"
        >
          <X className="w-3 h-3" />
        </button>
      </div>
    </motion.div>
  );
}

// ── Main sidebar ──────────────────────────────────────
interface ScheduleSidebarProps {
  tasks: Task[];
  onTaskUpdate?: (task: Task) => void;
  onClose?: () => void;
}

function backendEventToSidebarMeeting(event: BackendCalendarEvent): CalendarMeeting & { startDate: Date } {
  const start = new Date(event.start);
  const end = new Date(event.end);
  return {
    id: event.id,
    title: event.title,
    startHour: start.getHours() + start.getMinutes() / 60,
    durationHours: Math.max(0.25, (end.getTime() - start.getTime()) / (1000 * 60 * 60)),
    color: event.type === 'video'
      ? 'bg-sky-500/12 border-l-sky-500'
      : event.type === 'in-person'
      ? 'bg-emerald-500/12 border-l-emerald-500'
      : 'bg-violet-500/12 border-l-violet-500',
    type: event.type,
    attendees: event.attendees,
    location: event.location ?? undefined,
    day: 0, // not used in sidebar
    startDate: start,
  };
}

export function ScheduleSidebar({ tasks, onTaskUpdate, onClose }: ScheduleSidebarProps) {
  const [selectedDate, setSelectedDate] = useState(new Date());

  const goToPrev = () => setSelectedDate((d) => subDays(d, 1));
  const goToNext = () => setSelectedDate((d) => addDays(d, 1));
  const goToToday = () => setSelectedDate(new Date());

  const dateLabel = isToday(selectedDate)
    ? 'Today'
    : isTomorrow(selectedDate)
    ? 'Tomorrow'
    : isYesterday(selectedDate)
    ? 'Yesterday'
    : format(selectedDate, 'EEE, MMM d');

  // Fetch meetings for the week containing selectedDate
  const weekStart = startOfWeek(selectedDate, { weekStartsOn: 1 });
  const weekStartIso = weekStart.toISOString().split('T')[0];
  const { data: rawMeetings = [] } = useMeetings(weekStartIso);

  // Get meetings for this day
  const dayMeetings = useMemo(
    () => rawMeetings
      .map(backendEventToSidebarMeeting)
      .filter(m => {
        const d = m.startDate;
        return (
          d.getFullYear() === selectedDate.getFullYear() &&
          d.getMonth() === selectedDate.getMonth() &&
          d.getDate() === selectedDate.getDate()
        );
      }),
    [rawMeetings, selectedDate]
  );

  // Get tasks scheduled for this day
  const scheduledTasks = tasks.filter((t) => {
    if (!t.scheduledTime) return false;
    const sd = t.scheduledTime.date;
    return (
      sd.getFullYear() === selectedDate.getFullYear() &&
      sd.getMonth() === selectedDate.getMonth() &&
      sd.getDate() === selectedDate.getDate()
    );
  });

  const handleRemoveFromSchedule = useCallback(
    (taskId: string) => {
      const task = tasks.find((t) => t.id === taskId);
      if (task && onTaskUpdate) {
        onTaskUpdate({ ...task, scheduledTime: undefined });
      }
    },
    [tasks, onTaskUpdate]
  );

  // Total scheduled minutes (tasks only)
  const totalTaskMinutes = scheduledTasks.reduce(
    (sum, t) => sum + (t.scheduledTime?.durationMinutes || t.estimatedMinutes || 30),
    0
  );
  const totalMeetingMinutes = dayMeetings.reduce((sum, m) => sum + m.durationHours * 60, 0);

  return (
    <div className="w-[280px] border-l border-border bg-card flex flex-col h-full shrink-0">
      {/* Header */}
      <div className="px-3 py-3 border-b border-border space-y-2">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <CalendarDays className="w-4 h-4 text-accent" />
            <h3 className="text-sm font-semibold text-foreground">Schedule</h3>
          </div>
          {onClose && (
            <button
              onClick={onClose}
              className="p-1 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted transition-colors"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        {/* Day navigation */}
        <div className="flex items-center justify-between">
          <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={goToPrev}>
            <ChevronLeft className="w-4 h-4" />
          </Button>
          <button
            onClick={goToToday}
            className={cn(
              'text-sm font-medium transition-colors',
              isToday(selectedDate) ? 'text-accent' : 'text-foreground hover:text-accent'
            )}
          >
            {dateLabel}
          </button>
          <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={goToNext}>
            <ChevronRight className="w-4 h-4" />
          </Button>
        </div>

        {/* Summary */}
        <div className="flex items-center justify-between text-[10px] text-muted-foreground">
          <span>
            {dayMeetings.length} meeting{dayMeetings.length !== 1 ? 's' : ''}
            {scheduledTasks.length > 0 && ` · ${scheduledTasks.length} task${scheduledTasks.length !== 1 ? 's' : ''}`}
          </span>
          {(totalTaskMinutes + totalMeetingMinutes) > 0 && (
            <span>
              {Math.floor((totalTaskMinutes + totalMeetingMinutes) / 60)}h{' '}
              {(totalTaskMinutes + totalMeetingMinutes) % 60}m
            </span>
          )}
        </div>
      </div>

      {/* Time grid */}
      <div className="flex-1 overflow-y-auto px-3 py-2">
        <div className="relative">
          {HOURS.map((hour) => {
            const tasksAtHour = scheduledTasks.filter(
              (t) => t.scheduledTime?.startHour === hour
            );
            const meetingsAtHour = dayMeetings.filter(
              (m) => Math.floor(m.startHour) === hour
            );

            return (
              <DroppableTimeSlot key={hour} hour={hour} date={selectedDate}>
                {/* Meetings */}
                {meetingsAtHour.map((meeting) => (
                  <MeetingChip key={meeting.id} meeting={meeting} />
                ))}
                {/* Scheduled tasks */}
                <AnimatePresence>
                  {tasksAtHour.map((task) => (
                    <ScheduledTaskChip
                      key={task.id}
                      task={task}
                      onRemove={handleRemoveFromSchedule}
                    />
                  ))}
                </AnimatePresence>
              </DroppableTimeSlot>
            );
          })}
        </div>
      </div>

      {/* Footer hint */}
      <div className="px-3 py-2 border-t border-border">
        <p className="text-[10px] text-muted-foreground text-center">
          Drag tasks here to schedule them
        </p>
      </div>
    </div>
  );
}
