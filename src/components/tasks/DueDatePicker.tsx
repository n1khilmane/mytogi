import { Button } from '@/components/ui/button';
import { Calendar as CalendarComponent } from '@/components/ui/calendar';
import { X } from 'lucide-react';
import { addDays, nextMonday } from 'date-fns';

interface DueDatePickerProps {
  value?: Date;
  /** Called with the chosen date, or `undefined` when the user clears it. */
  onChange: (date: Date | undefined) => void;
  /** Invoked after any selection/clear so the host popover can close. */
  onClose?: () => void;
  /** Header label — defaults to "Due Date". */
  label?: string;
}

// Fixed quick-date presets shown as chips above the calendar. Kept here so the set
// (and any future additions) live in ONE place across every surface that embeds this.
const PRESETS: { label: string; get: () => Date }[] = [
  { label: 'Today', get: () => new Date() },
  { label: 'Tomorrow', get: () => addDays(new Date(), 1) },
  { label: 'Next Mon', get: () => nextMonday(new Date()) },
  { label: 'Next Week', get: () => addDays(new Date(), 7) },
];

/**
 * Shared due-date editor: "Due Date" header with an "×" to remove the date, a row of
 * quick-date preset chips, and a month calendar. Drop it inside a popover (e.g.
 * HoverEditPopover) and wire `onChange` to persist / `onClose` to dismiss.
 */
export function DueDatePicker({ value, onChange, onClose, label = 'Due Date' }: DueDatePickerProps) {
  const set = (d: Date | undefined) => { onChange(d); onClose?.(); };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-xs font-medium text-foreground">{label}</p>
        {value && (
          <button
            type="button"
            onClick={() => set(undefined)}
            title="Remove due date"
            aria-label="Remove due date"
            className="inline-flex items-center justify-center h-5 w-5 rounded text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>
      <div className="flex gap-1 flex-wrap">
        {PRESETS.map((p) => (
          <Button
            key={p.label}
            size="sm"
            variant="outline"
            className="h-6 px-2 text-xs"
            onClick={() => set(p.get())}
          >
            {p.label}
          </Button>
        ))}
      </div>
      <CalendarComponent
        mode="single"
        selected={value}
        onSelect={(d) => { if (d) set(d); }}
        className="rounded-md border pointer-events-auto"
      />
    </div>
  );
}
