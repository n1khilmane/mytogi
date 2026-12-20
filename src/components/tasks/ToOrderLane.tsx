import { useState } from 'react';
import { Task } from '@/types/task';
import { motion, AnimatePresence } from 'framer-motion';
import { useDraggable } from '@dnd-kit/core';
import { GripVertical, X } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * ToOrderLane — the dashboard "to order" queue: tasks accepted without an agenda
 * position ("N/A"). The user assigns each a 1-based position, which inserts it
 * into the agenda (shifting the rest) and removes it from this queue. Adapted
 * from the age-banded NeedsPriorityLane visual; the priority buttons are replaced
 * with a position stepper (1 = top … agendaCount+1 = bottom). Cards are also
 * draggable into the agenda list below (Dashboard's handleDragEnd splices any task
 * dropped over an ordered card into the agenda and renumbers it).
 */
interface ToOrderLaneProps {
  tasks: Task[];
  /** Number of tasks already in the agenda — bounds the position input (max = +1). */
  agendaCount: number;
  onSetPosition: (taskId: string, position: number) => void;
  onDismiss?: (taskId: string) => void;
}

function getAgeMs(createdAt: Date): number {
  return Date.now() - createdAt.getTime();
}

function getAgeBand(createdAt: Date): 'gray' | 'amber' | 'red' {
  const days = getAgeMs(createdAt) / (24 * 60 * 60 * 1000);
  if (days >= 3) return 'red';
  if (days >= 1) return 'amber';
  return 'gray';
}

const borderColors = { gray: '#94A3B8', amber: '#F59E0B', red: '#EF4444' };
const textColors = { gray: 'text-muted-foreground', amber: 'text-amber-500', red: 'text-red-500' };

function formatAge(createdAt: Date): string {
  const ms = getAgeMs(createdAt);
  const hours = Math.floor(ms / (60 * 60 * 1000));
  if (hours < 1) return 'Added just now';
  if (hours < 24) return `Added ${hours} hour${hours !== 1 ? 's' : ''} ago`;
  const days = Math.floor(hours / 24);
  return `Added ${days} day${days !== 1 ? 's' : ''} ago`;
}

function sortByAging(tasks: Task[]): Task[] {
  return [...tasks].sort((a, b) => {
    const bandOrder = { red: 0, amber: 1, gray: 2 };
    const bandA = bandOrder[getAgeBand(a.createdAt)];
    const bandB = bandOrder[getAgeBand(b.createdAt)];
    if (bandA !== bandB) return bandA - bandB;
    return a.createdAt.getTime() - b.createdAt.getTime();
  });
}

function ToOrderCard({
  task,
  agendaCount,
  onSetPosition,
  onDismiss,
}: {
  task: Task;
  agendaCount: number;
  onSetPosition: (position: number) => void;
  onDismiss?: () => void;
}) {
  // Free text while typing (so the field can be cleared / retyped); clamped to
  // [1, maxPos] on blur and on Set. The old numeric state snapped "" back to 1 on
  // every keystroke, which made retyping a position feel broken.
  const [pos, setPos] = useState('1');
  const band = getAgeBand(task.createdAt);
  const maxPos = agendaCount + 1;
  const parsedPos = Math.max(1, Math.min(maxPos, parseInt(pos, 10) || 1));
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: task.id });

  return (
    <motion.div
      ref={setNodeRef}
      layout
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, x: -80, height: 0, marginBottom: 0 }}
      transition={{ duration: 0.2, ease: 'easeOut' }}
      className="border rounded-lg overflow-hidden bg-card"
      style={{
        borderLeftWidth: 3,
        borderLeftColor: borderColors[band],
        borderColor: '#E5E7EB',
        boxShadow: '0 1px 2px rgba(0,0,0,0.06)',
      }}
    >
      <div className="flex items-center gap-3 px-3 py-2.5" style={{ opacity: isDragging ? 0.4 : 1 }}>
        <button
          type="button"
          {...listeners}
          {...attributes}
          className="p-0.5 rounded text-muted-foreground/50 hover:text-muted-foreground cursor-grab active:cursor-grabbing shrink-0 touch-none"
          title="Drag into the agenda"
        >
          <GripVertical className="w-4 h-4" />
        </button>
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-medium text-foreground leading-snug truncate">{task.title}</h3>
          <p className={cn('text-[11px] leading-snug mt-0.5', textColors[band])}>{formatAge(task.createdAt)}</p>
        </div>

        {/* Position stepper + set */}
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="text-[11px] text-muted-foreground">#</span>
          <input
            type="number"
            min={1}
            max={maxPos}
            value={pos}
            onChange={(e) => setPos(e.target.value)}
            onBlur={() => setPos(String(parsedPos))}
            onKeyDown={(e) => { if (e.key === 'Enter') onSetPosition(parsedPos); }}
            className="w-12 h-7 text-center text-xs rounded border border-border bg-background tabular-nums"
          />
          <button
            onClick={() => onSetPosition(parsedPos)}
            className="h-7 px-2.5 rounded bg-[hsl(var(--togi-violet))] text-white text-xs font-medium hover:opacity-90 transition-opacity"
          >
            Set
          </button>
        </div>

        {onDismiss && (
          <button
            onClick={onDismiss}
            className="p-1 rounded text-muted-foreground/40 hover:text-muted-foreground transition-colors shrink-0"
            title="Dismiss"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
    </motion.div>
  );
}

export function ToOrderLane({ tasks, agendaCount, onSetPosition, onDismiss }: ToOrderLaneProps) {
  const sorted = sortByAging(tasks);

  if (sorted.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-8 text-center">
        <p className="text-[13px] text-muted-foreground">Nothing to order — every task has an agenda position.</p>
      </div>
    );
  }

  return (
    <div className="space-y-1.5 mb-3">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground px-0.5">
        To order ({sorted.length}) — set a position, or drag a card into the agenda below
      </p>
      <AnimatePresence mode="popLayout">
        {sorted.map((task) => (
          <ToOrderCard
            key={task.id}
            task={task}
            agendaCount={agendaCount}
            onSetPosition={(p) => onSetPosition(task.id, p)}
            onDismiss={onDismiss ? () => onDismiss(task.id) : undefined}
          />
        ))}
      </AnimatePresence>
    </div>
  );
}
