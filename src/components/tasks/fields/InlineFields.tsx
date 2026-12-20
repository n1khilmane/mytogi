/**
 * Reusable inline metadata editors — the single source of truth for editing task
 * fields consistently across the detail panels (awaiting CommitmentDetailPanel,
 * dashboard TaskDetailPanel) and, later, elsewhere. Each is a small click-to-edit
 * control that calls back with the new value; persistence is the caller's job
 * (typically onUpdate -> useUpdateTask -> PATCH /api/tasks/{id}).
 */
import { useEffect, useRef, useState } from 'react';
import { Calendar as CalIcon, ChevronDown } from 'lucide-react';
import { format, addDays, nextMonday } from 'date-fns';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar } from '@/components/ui/calendar';
import { Button } from '@/components/ui/button';
import { DEFAULT_AREAS, getAreaColor } from '@/data/areas';
import { cn } from '@/lib/utils';
import type { TaskStatus } from '@/types/task';

/** Consistent "label · control" row for the 360px detail panels. */
export function FieldRow({
  label, children, className,
}: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn('flex items-start gap-2 py-[3px]', className)}>
      <span className="w-[84px] shrink-0 text-[11px] font-medium text-muted-foreground/70 pt-1">{label}</span>
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}

/** Grow a textarea to fit its content, so a long description isn't trapped in a
 *  fixed 3-row box. Height is capped by the element's max-height (then it scrolls). */
export function autosizeTextarea(el: HTMLTextAreaElement | null) {
  if (!el) return;
  el.style.height = 'auto';
  el.style.height = `${el.scrollHeight}px`;
}

/** Click-to-edit text (single line or multiline). Saves on blur / Enter (Cmd+Enter multiline). */
export function InlineEditableText({
  value, placeholder, onSave, multiline = false, textClassName = 'text-[12px]',
}: {
  value?: string;
  placeholder: string;
  onSave: (v: string | undefined) => void;
  multiline?: boolean;
  textClassName?: string;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value ?? '');
  const taRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { setDraft(value ?? ''); }, [value]);
  // Fit the editor to its content when opened and as you type.
  useEffect(() => { if (editing && multiline) autosizeTextarea(taRef.current); }, [editing, draft, multiline]);

  const commit = () => {
    setEditing(false);
    const trimmed = draft.trim();
    if ((value ?? '') !== trimmed) onSave(trimmed || undefined);
  };
  const cancel = () => { setDraft(value ?? ''); setEditing(false); };

  if (editing) {
    const cls = cn(
      'w-full bg-muted/30 rounded-md px-2 py-1 outline-none border border-border focus:border-togi-violet/50',
      textClassName,
    );
    return multiline ? (
      <textarea
        ref={taRef}
        autoFocus value={draft} rows={3}
        onChange={(e) => { setDraft(e.target.value); autosizeTextarea(e.target); }}
        onBlur={commit}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit(); if (e.key === 'Escape') cancel(); }}
        className={cn(cls, 'resize-y leading-relaxed overflow-auto max-h-[50vh] min-h-[64px]')}
      />
    ) : (
      <input
        autoFocus value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') cancel(); }}
        className={cls}
      />
    );
  }

  return (
    <button
      onClick={() => setEditing(true)}
      className={cn(
        'w-full text-left rounded px-1 -mx-1 hover:bg-muted/20 transition-colors whitespace-pre-wrap break-words',
        textClassName,
        value ? 'text-foreground' : 'text-muted-foreground/50 italic',
      )}
    >
      {value || placeholder}
    </button>
  );
}

/** Calendar popover for a date field, with a Clear action. `icon` defaults to a
 *  calendar (due dates); pass e.g. Bell for reminders. */
export function InlineDate({
  value, onChange, placeholder, icon: Icon = CalIcon,
}: {
  value?: Date; onChange: (d?: Date) => void; placeholder: string;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button className={cn(
          'inline-flex items-center gap-1 text-[12px] rounded px-1 -mx-1 hover:bg-muted/20',
          value ? 'text-foreground' : 'text-muted-foreground/50 italic',
        )}>
          <Icon className="w-3 h-3 shrink-0" />
          {value ? format(value, 'MMM d, yyyy') : placeholder}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start">
        <div className="flex gap-1 flex-wrap p-2 pb-1">
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(new Date()); setOpen(false); }}>Today</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(addDays(new Date(), 1)); setOpen(false); }}>Tomorrow</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(nextMonday(new Date())); setOpen(false); }}>Next Mon</Button>
          <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => { onChange(addDays(new Date(), 7)); setOpen(false); }}>Next Week</Button>
        </div>
        <Calendar
          mode="single" selected={value}
          onSelect={(d) => { onChange(d ?? undefined); setOpen(false); }}
          initialFocus className="p-3 pointer-events-auto"
        />
        {value && (
          <button
            onClick={() => { onChange(undefined); setOpen(false); }}
            className="w-full text-[11px] text-muted-foreground hover:text-foreground py-1.5 border-t border-border"
          >
            Clear
          </button>
        )}
      </PopoverContent>
    </Popover>
  );
}

/** Functional-area dropdown (DEFAULT_AREAS + consistent colors). */
export function InlineArea({ value, onChange }: { value?: string; onChange: (a?: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button className={cn(
          'inline-flex items-center gap-1.5 text-[12px] rounded px-1 -mx-1 hover:bg-muted/20',
          value ? 'text-foreground' : 'text-muted-foreground/50 italic',
        )}>
          {value ? (
            <>
              <span className="inline-block rounded-full shrink-0" style={{ width: 8, height: 8, background: getAreaColor(value) }} />
              {value}
            </>
          ) : 'Set area'}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="p-1 w-44">
        <div className="flex flex-col">
          {DEFAULT_AREAS.map((a) => (
            <button
              key={a}
              onClick={() => { onChange(a); setOpen(false); }}
              className={cn(
                'flex items-center gap-2 px-2 py-1.5 rounded text-[12px] text-left transition-colors',
                a === value ? 'bg-muted/60 font-medium' : 'hover:bg-muted/40',
              )}
            >
              <span className="inline-block rounded-full shrink-0" style={{ width: 8, height: 8, background: getAreaColor(a) }} />
              {a}
            </button>
          ))}
          <div className="my-1 h-px bg-border/60" />
          <button
            onClick={() => { onChange(undefined); setOpen(false); }}
            className="flex items-center gap-2 px-2 py-1.5 rounded text-[12px] text-left text-muted-foreground hover:bg-muted/40"
          >
            <span className="inline-block rounded-full border border-muted-foreground/30 shrink-0" style={{ width: 8, height: 8 }} />
            None
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** Estimated-minutes field: presets + custom entry. */
export function InlineMinutes({ value, onChange }: { value?: number; onChange: (m?: number) => void }) {
  const [open, setOpen] = useState(false);
  const presets = [15, 30, 60];
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button className={cn('text-[12px] rounded px-1 -mx-1 hover:bg-muted/20', value ? 'text-foreground' : 'text-muted-foreground/50 italic')}>
          {value ? `${value} min` : 'Set estimate'}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="p-2 w-44">
        <div className="flex gap-1 mb-2">
          {presets.map((p) => (
            <button
              key={p}
              onClick={() => { onChange(p); setOpen(false); }}
              className={cn(
                'flex-1 px-2 py-1 rounded text-[11px] border transition-colors',
                p === value ? 'bg-togi-violet/10 border-togi-violet/40 text-togi-violet' : 'border-border hover:bg-muted/40',
              )}
            >
              {p >= 60 ? `${p / 60}h` : `${p}m`}
            </button>
          ))}
        </div>
        <input
          type="number" min={1} max={600} defaultValue={value ?? ''} placeholder="Custom minutes"
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              const n = parseInt((e.target as HTMLInputElement).value, 10);
              onChange(Number.isFinite(n) && n > 0 ? n : undefined);
              setOpen(false);
            }
          }}
          className="w-full text-[12px] bg-muted/30 rounded px-2 py-1 outline-none border border-border focus:border-togi-violet/50"
        />
      </PopoverContent>
    </Popover>
  );
}

const STATUS_OPTIONS: { value: TaskStatus; label: string }[] = [
  { value: 'not-categorized', label: 'Not categorized' },
  { value: 'needs-attention', label: 'Needs attention' },
  { value: 'pending', label: 'Awaiting' },
  { value: 'scheduled', label: 'Scheduled' },
  { value: 'completed', label: 'Completed' },
];

/** Status dropdown. */
export function InlineStatus({ value, onChange }: { value: TaskStatus; onChange: (s: TaskStatus) => void }) {
  const [open, setOpen] = useState(false);
  const label = STATUS_OPTIONS.find((o) => o.value === value)?.label ?? value;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button className="inline-flex items-center gap-1 text-[12px] text-foreground rounded px-1 -mx-1 hover:bg-muted/20">
          {label} <ChevronDown className="w-3 h-3 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="p-1 w-44">
        {STATUS_OPTIONS.map((o) => (
          <button
            key={o.value}
            onClick={() => { onChange(o.value); setOpen(false); }}
            className={cn(
              'w-full flex items-center px-2 py-1.5 rounded text-[12px] text-left transition-colors',
              o.value === value ? 'bg-muted/60 font-medium' : 'hover:bg-muted/40',
            )}
          >
            {o.label}
          </button>
        ))}
      </PopoverContent>
    </Popover>
  );
}

/** Link + optional label editor. */
export function InlineLink({
  url, label, onSave,
}: { url?: string; label?: string; onSave: (url?: string, label?: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [u, setU] = useState(url ?? '');
  const [l, setL] = useState(label ?? '');
  useEffect(() => { setU(url ?? ''); setL(label ?? ''); }, [url, label]);

  const commit = () => {
    setEditing(false);
    const uu = u.trim();
    onSave(uu || undefined, uu ? (l.trim() || undefined) : undefined);
  };

  if (editing) {
    return (
      <div className="space-y-1">
        <input
          autoFocus value={u} onChange={(e) => setU(e.target.value)} placeholder="https://…"
          onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') setEditing(false); }}
          className="w-full text-[12px] bg-muted/30 rounded px-2 py-1 outline-none border border-border focus:border-togi-violet/50"
        />
        <input
          value={l} onChange={(e) => setL(e.target.value)} placeholder="Label (optional)" onBlur={commit}
          onKeyDown={(e) => { if (e.key === 'Enter') commit(); if (e.key === 'Escape') setEditing(false); }}
          className="w-full text-[12px] bg-muted/30 rounded px-2 py-1 outline-none border border-border focus:border-togi-violet/50"
        />
      </div>
    );
  }

  return url ? (
    <span className="inline-flex items-center gap-1.5 max-w-full">
      <a href={url} target="_blank" rel="noreferrer" className="text-togi-sky hover:underline truncate text-[12px]">
        {label || url}
      </a>
      <button onClick={() => setEditing(true)} className="text-[11px] text-muted-foreground hover:text-foreground shrink-0">edit</button>
    </span>
  ) : (
    <button onClick={() => setEditing(true)} className="text-[12px] text-muted-foreground/50 italic hover:text-foreground rounded px-1 -mx-1">
      Add link
    </button>
  );
}
