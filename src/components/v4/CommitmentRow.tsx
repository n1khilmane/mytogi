/**
 * v4 My commitments row (44px). Left bar from rules.barColor, round complete checkbox, title
 * with the subtask count circle (toggles the inline list) and the hover "+" quick-add right
 * after it, the AI-reasoning line under the title (eye popover, on by default), meta cluster
 * (area badge · link · source · due — fixed slots so icons line up down the list). With
 * `onUpdate` the area badge, due cell and link icon
 * open pickers on the row (prototype row menus); without it they are static (tray, WOO).
 * Subtasks are child tasks (`parentId`), same as the v14 panel.
 */
import { useState, type DragEvent, type ReactNode } from 'react';
import { Calendar, Link2, Mail, GripVertical, Plus } from 'lucide-react';
import type { Task } from '@/types/task';
import { trackUiEvent } from '@/lib/uiEvents';
import { pickReasoning } from '@/lib/mappers';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { MenuItem } from '@/components/commitment/primitives';
import { barColor, dueLabel, isDone, daysUntil, DUE_PRESETS, presetDate, type RowColumns } from './rules';
import { DOMAIN_NAMES, domainOf, RADIUS, ROW_H, SHADOW_HOVER, SHADOW_XS, T } from './tokens';
import { hexAlpha } from '@/components/commitment/v14';


export function Checkbox({ done, label, onToggle, size = 16 }: { done: boolean; label: string; onToggle: () => void; size?: number }) {
  return (
    <span
      role="checkbox"
      aria-checked={done}
      aria-label={label}
      title={label}
      onClick={(e) => { e.stopPropagation(); onToggle(); }}
      style={{
        width: size, height: size, borderRadius: size / 2, flex: 'none', cursor: 'pointer',
        border: `1.5px solid ${done ? T.done : '#c4c9d4'}`, background: done ? T.done : '#fff',
        display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#fff', fontSize: size * 0.6, lineHeight: 1,
      }}
    >
      {done ? '✓' : ''}
    </span>
  );
}

/** Row-level picker on a meta cell: a controlled popover whose clicks never reach the row. */
function Picker({ label, title, trigger, children }: { label: string; title: string; trigger: ReactNode; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" aria-label={label} title={title} onClick={(e) => e.stopPropagation()} style={{ border: 'none', background: 'transparent', padding: 0, display: 'flex', cursor: 'pointer' }}>
          {trigger}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="p-1 w-56" onClick={(e) => e.stopPropagation()}>{children(() => setOpen(false))}</PopoverContent>
    </Popover>
  );
}

/** Domain badge; with `onChange` it opens the domain picker (undefined = no area). */
export function AreaBadge({ area, onChange }: { area?: string; onChange?: (area: string | undefined) => void }) {
  const d = domainOf(area);
  const badge = d
    ? <span title={onChange ? undefined : area} style={{ width: 18, height: 16, borderRadius: 4, flex: 'none', background: hexAlpha(d.color, 0.15), color: d.color, fontSize: 9, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{d.code}</span>
    : <span title={onChange ? undefined : 'No area'} style={{ width: 18, height: 16, borderRadius: 4, border: `1px dashed ${T.muted}`, flex: 'none' }} />;
  if (!onChange) return badge;
  return (
    <Picker label="Area" title={d ? `${area} — click to change` : 'No area — click to set'} trigger={badge}>
      {(close) => (
        <>
          {DOMAIN_NAMES.map((n) => (
            <MenuItem key={n} active={n === area} onClick={() => { onChange(n); close(); }}>
              <span style={{ width: 8, height: 8, borderRadius: 4, background: domainOf(n)!.color, flex: 'none' }} />
              <span style={{ fontSize: 13 }}>{n}</span>
            </MenuItem>
          ))}
          {area && <MenuItem onClick={() => { onChange(undefined); close(); }}><span style={{ fontSize: 13, color: T.text2 }}>No area</span></MenuItem>}
        </>
      )}
    </Picker>
  );
}

/** Due cell ("Today" / "Tmr" / "M/D", red when late); with `onChange` it opens the due presets. */
export function DueCell({ due, label, onChange }: { due?: Date; label?: string; onChange?: (due: Date | undefined) => void }) {
  const n = daysUntil(due);
  const late = n != null && n < 0;
  const cell = (
    <span title={onChange ? undefined : label} style={{ width: 56, flex: 'none', display: 'flex', alignItems: 'center', justifyContent: 'flex-end', gap: 4, fontSize: 12, color: late ? T.red : T.text2, fontWeight: late ? 600 : 400 }}>
      <Calendar size={13} strokeWidth={1.75} color={late ? T.red : T.icon} />
      {dueLabel(due)}
    </span>
  );
  if (!onChange) return cell;
  return (
    <Picker label="Due date" title={label ? `${label} — click to change` : 'Click to set the due date'} trigger={cell}>
      {(close) => DUE_PRESETS.map(([name, days]) => (
        <MenuItem key={name} onClick={() => { onChange(presetDate(days)); close(); }}>{name}</MenuItem>
      ))}
    </Picker>
  );
}

/** "Paste a link…" — Enter or Save. */
function LinkInput({ onSave }: { onSave: (link: string) => void }) {
  const [v, setV] = useState('');
  const save = () => { const l = v.trim(); if (l) onSave(l); };
  return (
    <span style={{ display: 'flex', gap: 4, padding: 2 }}>
      <input
        autoFocus
        value={v}
        onChange={(e) => setV(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } }}
        placeholder="Paste a link…"
        aria-label="Link URL"
        style={{ flex: 1, minWidth: 0, height: 26, fontSize: 12, border: `1px solid ${T.border}`, borderRadius: 4, padding: '0 8px', outline: 'none' }}
      />
      <button type="button" onClick={save} style={{ height: 26, padding: '0 8px', fontSize: 12, borderRadius: 4, border: 'none', background: T.brand, color: '#fff', cursor: 'pointer' }}>Save</button>
    </span>
  );
}

export function SubtaskCount({ n, open, onToggle }: { n: number; open: boolean; onToggle: () => void }) {
  return (
    <button
      type="button"
      title={open ? 'Hide subtasks' : `Show ${n} subtask${n > 1 ? 's' : ''}`}
      onClick={(e) => { e.stopPropagation(); onToggle(); }}
      style={{
        width: 18, height: 18, borderRadius: 9, flex: 'none', border: 'none', cursor: 'pointer', fontSize: 10, fontWeight: 600,
        background: open ? T.brand : T.hairline, color: open ? '#fff' : '#3b4456', display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}
    >
      {n}
    </button>
  );
}

/** Enter saves and opens the next input; empty Enter, Esc, or blur when empty closes. */
export function SubtaskQuickAdd({ onAdd, onClose }: { onAdd: (title: string) => void; onClose: () => void }) {
  const [v, setV] = useState('');
  return (
    <input
      autoFocus
      value={v}
      onChange={(e) => setV(e.target.value)}
      onClick={(e) => e.stopPropagation()}
      onBlur={() => { if (!v.trim()) onClose(); }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') { e.preventDefault(); onClose(); }
        if (e.key === 'Enter') { e.preventDefault(); if (v.trim()) { onAdd(v.trim()); setV(''); } else onClose(); }
      }}
      placeholder="Add subtask… Enter saves and starts the next, Esc closes"
      style={{ flex: 1, minWidth: 0, height: 28, border: 'none', outline: 'none', background: 'transparent', fontSize: 13, color: T.navy }}
    />
  );
}

export interface CommitmentRowProps {
  task: Task;
  subtasks: Task[];
  selected: boolean;
  columns: RowColumns;
  /** Left slot (order-mode grip / rank). */
  lead?: ReactNode;
  draggable?: boolean;
  /** To-sort hover on the middle of the row ("Add as subtask of …"): lavender background. */
  nestHover?: boolean;
  onSelect: () => void;
  onToggleDone: (t: Task) => void;
  onAddSubtask: (title: string) => void;
  /** Row pickers (area · due · link) write through here; absent = static meta cells. */
  onUpdate?: (updates: Partial<Pick<Task, 'area' | 'dueDate' | 'link'>>) => void;
  onOpenSource?: () => void;
  onDragStart?: (e: DragEvent<HTMLDivElement>) => void;
  onDragEnd?: (e: DragEvent<HTMLDivElement>) => void;
}

export function CommitmentRow({
  task, subtasks, selected, columns, lead, draggable, nestHover, onSelect, onToggleDone, onAddSubtask, onUpdate, onOpenSource, onDragStart, onDragEnd,
}: CommitmentRowProps) {
  const [hover, setHover] = useState(false);
  const [subsOpen, setSubsOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const done = isDone(task);
  const bar = barColor(task.dueDate, done);
  const expanded = subsOpen || adding;
  const why = columns.reasoning ? pickReasoning(task.contextReasoning, task.description, task.title) : undefined;

  return (
    <div data-task-card data-task-id={task.id}>
      <div
        draggable={draggable}
        onDragStart={onDragStart}
        onDragEnd={onDragEnd}
        onClick={onSelect}
        onMouseEnter={() => setHover(true)}
        onMouseLeave={() => setHover(false)}
        style={{
          position: 'relative', display: 'flex', alignItems: 'center', gap: 12, minHeight: ROW_H, padding: '5px 12px 5px 14px',
          background: selected ? T.rowSelected : nestHover ? T.brandSoft : '#fff', border: `1px solid ${selected ? T.selectedBorder : T.border}`,
          borderRadius: expanded ? `${RADIUS}px ${RADIUS}px 0 0` : RADIUS, boxShadow: hover ? SHADOW_HOVER : SHADOW_XS,
          opacity: done ? 0.6 : 1, cursor: 'pointer', transition: 'box-shadow 120ms',
        }}
      >
        {draggable && (
          <span data-testid="drag-grip" title="Drag to reorder, or drop onto a row to make it a subtask" style={{ position: 'absolute', left: -18, top: '50%', transform: 'translateY(-50%)', display: 'flex', color: T.icon, opacity: hover ? 0.9 : 0.35, cursor: 'grab', transition: 'opacity 120ms' }}>
            <GripVertical size={14} strokeWidth={1.75} />
          </span>
        )}
        {bar && <span data-testid="row-bar" data-color={bar} style={{ position: 'absolute', left: -1, top: -1, bottom: -1, width: 3, borderRadius: `${RADIUS}px 0 0 ${RADIUS}px`, background: bar }} />}
        {lead}
        <Checkbox done={done} label={done ? 'Completed — click to reopen' : 'Mark complete'} onToggle={() => onToggleDone(task)} />
        <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
            <span style={{ minWidth: 0, fontSize: 14, color: T.navy, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', textDecoration: done ? 'line-through' : 'none' }}>
              {task.title || <span style={{ color: T.muted }}>What needs to be done?</span>}
            </span>
            {subtasks.length > 0 && <SubtaskCount n={subtasks.length} open={subsOpen} onToggle={() => { trackUiEvent('v4.row.subtask_count', { open: !subsOpen }); setSubsOpen(o => !o); }} />}
            {hover && !done && (
              <button
                type="button"
                title="Add a subtask"
                aria-label="Add subtask"
                className="hover:bg-[#f3f0ff]"
                onClick={(e) => { e.stopPropagation(); trackUiEvent('v4.row.subtask_plus'); setAdding(true); }}
                style={{ width: 20, height: 20, borderRadius: 10, border: 'none', background: 'transparent', color: T.brand, cursor: 'pointer', flex: 'none', display: 'flex', alignItems: 'center', justifyContent: 'center' }}
              >
                <Plus size={14} strokeWidth={2.2} />
              </button>
            )}
          </span>
          {why && (
            <span title="AI reasoning" style={{ fontSize: 12, color: T.brand, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{why}</span>
          )}
        </div>
        {/* Fixed slots (area · link · source · due) so the icons line up down the list; a row without a link or source keeps the empty slot. */}
        <span style={{ display: 'flex', alignItems: 'center', gap: 12, flex: 'none' }}>
          {columns.area && <AreaBadge area={task.area} onChange={onUpdate ? (area) => onUpdate({ area }) : undefined} />}
          {columns.estimate && <span style={{ width: 40, textAlign: 'right', fontSize: 12, color: T.text2, flex: 'none' }}>{task.estimatedMinutes ? `${task.estimatedMinutes}m` : ''}</span>}
          {columns.link && (
            <span data-testid="link-slot" style={{ width: 15, height: 15, display: 'flex', alignItems: 'center', flex: 'none' }}>
              {task.link ? (
                <a href={task.link} target="_blank" rel="noreferrer" title={task.linkLabel || task.link} onClick={(e) => e.stopPropagation()} style={{ display: 'flex', color: T.brand }}>
                  <Link2 size={14} strokeWidth={1.75} />
                </a>
              ) : hover && (onUpdate ? (
                <Picker label="Link" title="Add a link" trigger={<Link2 size={14} strokeWidth={1.75} color={T.muted} />}>
                  {(close) => <LinkInput onSave={(link) => { onUpdate({ link }); close(); }} />}
                </Picker>
              ) : (
                <span title="No link" style={{ display: 'flex', color: T.muted }}><Link2 size={14} strokeWidth={1.75} /></span>
              ))}
            </span>
          )}
          {columns.source && (
            <span data-testid="source-slot" style={{ width: 15, height: 15, display: 'flex', alignItems: 'center', flex: 'none' }}>
              {task.sourceThreadId && (
                <button type="button" title={`Open thread “${task.sourceSubject || task.sourceRef || 'source'}”`} onClick={(e) => { e.stopPropagation(); onOpenSource?.(); }} style={{ display: 'flex', border: 'none', background: 'transparent', color: T.icon, cursor: 'pointer', padding: 0 }}>
                  <Mail size={14} strokeWidth={1.75} />
                </button>
              )}
            </span>
          )}
          {columns.due && <DueCell due={task.dueDate} label={task.dueDate ? `Due ${task.dueDate.toLocaleDateString()}` : 'No due date'} onChange={onUpdate ? (dueDate) => onUpdate({ dueDate }) : undefined} />}
        </span>
      </div>

      {expanded && (
        <div style={{ border: `1px solid ${T.border}`, borderTop: 'none', borderRadius: `0 0 ${RADIUS}px ${RADIUS}px`, background: '#fff', padding: '4px 12px 6px 42px' }}>
          {adding && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, height: 28 }}>
              <span style={{ width: 14, height: 14, borderRadius: 7, border: `1.5px dashed ${T.selectedBorder}`, flex: 'none' }} />
              <SubtaskQuickAdd onAdd={(title) => { onAddSubtask(title); setSubsOpen(true); }} onClose={() => setAdding(false)} />
            </div>
          )}
          {subsOpen && subtasks.map((s) => (
            <div key={s.id} style={{ display: 'flex', alignItems: 'center', gap: 10, height: 28 }}>
              <Checkbox size={14} done={isDone(s)} label={isDone(s) ? 'Done — click to reopen' : 'Mark subtask complete'} onToggle={() => onToggleDone(s)} />
              <span style={{ fontSize: 13, color: isDone(s) ? T.muted : T.navy, textDecoration: isDone(s) ? 'line-through' : 'none', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{s.title}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
