import { useState } from 'react';
import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, TouchSensor,
  useDraggable, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragStartEvent,
} from '@dnd-kit/core';
import { Bot, CalendarDays, Clock, Layers, MessageSquare, Paperclip, User as UserIcon } from 'lucide-react';
import type { FeedbackDashboardRow, FeedbackDevStatus } from '@/lib/api';
import { cn } from '@/lib/utils';
import {
  AREA_META, PRIORITY_META, STATUS_META, TICKET_TYPE_META, deadlineLabel, featureLabel, ticketId,
} from '@/components/feedback/feedbackMeta';

export interface BoardColumn {
  status: FeedbackDevStatus;
  rows: FeedbackDashboardRow[];
  total: number;
  loading: boolean;
}

/** Kanban of feedback tickets. Dropping a card on another column calls onMove;
 *  the page decides whether that needs a resolution note first. */
export function FeedbackBoard({ columns, onOpen, onMove }: {
  columns: BoardColumn[];
  onOpen: (row: FeedbackDashboardRow) => void;
  onMove: (row: FeedbackDashboardRow, to: FeedbackDevStatus) => void;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 200, tolerance: 6 } }),
    // Space picks a card up; Enter is left free to open it.
    useSensor(KeyboardSensor, { keyboardCodes: { start: ['Space'], cancel: ['Escape'], end: ['Space'] } }),
  );
  const [dragging, setDragging] = useState<FeedbackDashboardRow | null>(null);

  function handleStart(e: DragStartEvent) {
    setDragging((e.active.data.current?.row as FeedbackDashboardRow) ?? null);
  }
  function handleEnd(e: DragEndEvent) {
    setDragging(null);
    const row = e.active.data.current?.row as FeedbackDashboardRow | undefined;
    const to = e.over?.id as FeedbackDevStatus | undefined;
    if (row && to && to !== row.devStatus) onMove(row, to);
  }

  return (
    <DndContext sensors={sensors} onDragStart={handleStart} onDragEnd={handleEnd} onDragCancel={() => setDragging(null)}>
      <div className="overflow-x-auto pb-6">
        <div
          className="grid gap-3"
          style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(240px, 1fr))`, minWidth: columns.length * 252 }}
        >
          {columns.map((col) => (
            <Column key={col.status} column={col} onOpen={onOpen} />
          ))}
        </div>
      </div>
      <DragOverlay>{dragging ? <TicketCard row={dragging} overlay /> : null}</DragOverlay>
    </DndContext>
  );
}

function Column({ column, onOpen }: { column: BoardColumn; onOpen: (row: FeedbackDashboardRow) => void }) {
  const { setNodeRef, isOver } = useDroppable({ id: column.status });
  const meta = STATUS_META[column.status];
  const parked = column.status === 'long_term' || column.status === 'archived';
  return (
    <section
      ref={setNodeRef}
      aria-label={meta.label}
      className={cn(
        'flex min-h-[240px] flex-col rounded-xl border bg-muted/30 transition-colors',
        parked && 'border-dashed bg-transparent',
        isOver && 'border-primary bg-primary/5',
      )}
    >
      <header className="flex items-center gap-2 px-3 pb-2 pt-3 text-[13px] font-semibold">
        <span className={cn('h-2 w-2 rounded-full', meta.dot)} />
        {meta.label}
        <span className="font-medium tabular-nums text-muted-foreground">{column.total}</span>
        {meta.hint && <span className="ml-auto text-[11px] font-normal text-muted-foreground">{meta.hint}</span>}
      </header>
      <div className="flex flex-col gap-2 px-2 pb-3">
        {column.loading && column.rows.length === 0 && (
          <div className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">Loading…</div>
        )}
        {!column.loading && column.rows.length === 0 && (
          <div className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">Drop a card here</div>
        )}
        {column.rows.map((row) => (
          <DraggableCard key={row.id} row={row} onOpen={onOpen} />
        ))}
        {column.total > column.rows.length && (
          <p className="px-1 text-center text-[11px] text-muted-foreground">
            Showing {column.rows.length} of {column.total}. Use List view for the rest.
          </p>
        )}
      </div>
    </section>
  );
}

function DraggableCard({ row, onOpen }: { row: FeedbackDashboardRow; onOpen: (row: FeedbackDashboardRow) => void }) {
  const { attributes, listeners, setNodeRef, isDragging } = useDraggable({ id: row.id, data: { row } });
  return (
    <div
      ref={setNodeRef}
      {...attributes}
      {...listeners}
      aria-label={`Open ${ticketId(row)}: ${row.title}`}
      onClick={() => onOpen(row)}
      onKeyDown={(e) => { if (e.key === 'Enter') onOpen(row); }}
      className={cn('rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring', isDragging && 'opacity-40')}
    >
      <TicketCard row={row} />
    </div>
  );
}

/** Type chip (tooltip names the feature it came from) plus the area chip once triaged. */
export function TypeBadge({ row }: { row: Pick<FeedbackDashboardRow, 'ticketType' | 'pipeline' | 'area'> }) {
  const meta = TICKET_TYPE_META[row.ticketType];
  const Icon = meta.fromTogi ? Bot : UserIcon;
  const feature = featureLabel(row.pipeline);
  return (
    <>
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold',
        meta.fromTogi ? 'bg-cyan-100 text-cyan-800 dark:bg-cyan-950 dark:text-cyan-300'
          : 'bg-violet-100 text-violet-800 dark:bg-violet-950 dark:text-violet-300',
      )}
      title={meta.fromTogi ? `From Togi${feature ? `: ${feature}` : ''}` : 'From the team'}
    >
      <Icon className="h-3 w-3" />
      {meta.label}
    </span>
    {row.area && row.area !== row.ticketType && (
      <span className="ml-1 inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-[11px] font-semibold text-muted-foreground" title="Area">
        {AREA_META[row.area].label}
      </span>
    )}
    </>
  );
}

export function Avatar({ name }: { name: string | null }) {
  return (
    <span
      title={name ?? 'Unassigned'}
      className={cn(
        'inline-grid h-[22px] w-[22px] flex-none place-items-center rounded-full text-[10px] font-bold',
        name ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground',
      )}
    >
      {name ? name.slice(0, 1).toUpperCase() : '?'}
    </span>
  );
}

export function TicketCard({ row, overlay }: { row: FeedbackDashboardRow; overlay?: boolean }) {
  const pr = PRIORITY_META[row.priority];
  const due = deadlineLabel(row);
  return (
    <div
      className={cn(
        'flex cursor-grab select-none flex-col gap-2 rounded-lg border bg-card p-2.5 text-left shadow-sm hover:border-primary/40',
        overlay && 'rotate-2 shadow-lg',
      )}
    >
      <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
        <span className="font-mono text-[11px]">{ticketId(row)}</span>
        <TypeBadge row={row} />
        {row.caseCount > 1 && (
          <span className="inline-flex items-center gap-1 rounded-full border px-1.5 text-[11px] font-semibold tabular-nums text-foreground" title="Grouped corrections">
            <Layers className="h-3 w-3" />
            {row.caseCount} cases
          </span>
        )}
        <span className="ml-auto"><Avatar name={row.assigneeName} /></span>
      </div>
      <p className="text-[13.5px] font-medium leading-snug">{row.title}</p>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1">
          <i className={cn('inline-block h-2 w-2 rounded-sm', pr.swatch)} />
          {pr.label}
        </span>
        {due && (
          <span className={cn(
            'inline-flex items-center gap-1 tabular-nums',
            due.tone === 'over' && 'font-semibold text-rose-600',
            due.tone === 'soon' && 'font-semibold text-amber-600',
          )}
          >
            {row.devStatus === 'new' ? <Clock className="h-3 w-3" /> : <CalendarDays className="h-3 w-3" />}
            {due.text}
          </span>
        )}
        <span className="ml-auto inline-flex items-center gap-2">
          {row.attachmentCount > 0 && <span className="inline-flex items-center gap-0.5"><Paperclip className="h-3 w-3" />{row.attachmentCount}</span>}
          {row.commentCount > 0 && <span className="inline-flex items-center gap-0.5"><MessageSquare className="h-3 w-3" />{row.commentCount}</span>}
        </span>
      </div>
    </div>
  );
}
