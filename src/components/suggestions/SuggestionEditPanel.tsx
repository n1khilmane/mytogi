import { useState, useEffect } from 'react';
import { Calendar as CalendarIcon, Check, X } from 'lucide-react';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { DueDatePicker } from '@/components/tasks/DueDatePicker';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { cn } from '@/lib/utils';
import { format } from 'date-fns';
import type { AISuggestion } from '@/types/task';
import type { AcceptCommitmentPayload } from '@/lib/api';

const TIME_PRESETS = [
  { label: '15m', minutes: 15 },
  { label: '30m', minutes: 30 },
  { label: '1h', minutes: 60 },
];

interface Props {
  open: boolean;
  suggestion: AISuggestion;
  onCancel: () => void;
  onAccept: (overrides: AcceptCommitmentPayload) => void | Promise<void>;
}

export function SuggestionEditPanel({ open, suggestion, onCancel, onAccept }: Props) {
  const [title, setTitle] = useState(suggestion.title);
  const [description, setDescription] = useState(suggestion.description ?? '');
  const [priority, setPriority] = useState<number>(suggestion.suggestedPriority ?? 50);
  const [estimatedMinutes, setEstimatedMinutes] = useState<number | null>(suggestion.estimatedMinutes ?? null);
  const [customMinutes, setCustomMinutes] = useState('');
  const [dueDate, setDueDate] = useState<Date | null>(suggestion.suggestedDueDate ?? null);
  const [notes, setNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [datePopoverOpen, setDatePopoverOpen] = useState(false);

  useEffect(() => {
    if (open) {
      setTitle(suggestion.title);
      setDescription(suggestion.description ?? '');
      setPriority(suggestion.suggestedPriority ?? 50);
      setEstimatedMinutes(suggestion.estimatedMinutes ?? null);
      setCustomMinutes('');
      setDueDate(suggestion.suggestedDueDate ?? null);
      setNotes('');
      setSubmitting(false);
    }
  }, [open, suggestion]);

  async function handleAccept() {
    if (submitting || !title.trim()) return;
    setSubmitting(true);
    try {
      await onAccept({
        title,
        description: description || undefined,
        priority,
        estimatedMinutes: estimatedMinutes ?? undefined,
        dueDate: dueDate ? dueDate.toISOString() : undefined,
        notes: notes || undefined,
      });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onCancel(); }}>
      <DialogContent className="sm:max-w-lg p-0 gap-0 overflow-hidden">
        <DialogHeader className="px-5 pt-5 pb-3 border-b">
          <DialogTitle className="text-sm text-muted-foreground">Edit & accept</DialogTitle>
          <div className="flex items-start gap-2 mt-2">
            <div className="w-4 h-4 rounded-full border-2 border-muted-foreground/40 mt-1 shrink-0" />
            <Textarea
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              rows={2}
              className="flex-1 border-none resize-none text-base font-semibold p-0 focus-visible:ring-0"
              placeholder="Title"
            />
          </div>
          <Input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Add description…"
            className="border-none p-0 pl-6 text-xs text-muted-foreground focus-visible:ring-0 bg-transparent"
          />
        </DialogHeader>

        <div className="px-5 py-4 space-y-5 max-h-[55vh] overflow-y-auto">
          {/* ESTIMATED TIME */}
          <section>
            <p className="text-[10px] font-bold tracking-wider uppercase text-muted-foreground mb-2">Estimated Time</p>
            <div className="flex flex-wrap gap-2 items-center">
              {TIME_PRESETS.map((preset) => {
                const active = estimatedMinutes === preset.minutes && customMinutes === '';
                return (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => { setEstimatedMinutes(preset.minutes); setCustomMinutes(''); }}
                    className={cn(
                      'px-3 py-1 rounded-full text-xs font-medium border transition-colors',
                      active
                        ? 'bg-togi-violet text-white border-togi-violet'
                        : 'bg-transparent text-foreground border-border hover:border-muted-foreground/40'
                    )}
                  >
                    {preset.label}
                  </button>
                );
              })}
              <div className="flex items-center gap-1">
                <input
                  type="number"
                  placeholder="—"
                  min={1}
                  value={customMinutes}
                  onChange={(e) => {
                    setCustomMinutes(e.target.value);
                    const n = parseInt(e.target.value);
                    if (!isNaN(n) && n > 0) setEstimatedMinutes(n);
                  }}
                  className={cn(
                    'w-12 px-2 py-1 rounded-full text-xs text-center bg-transparent outline-none border transition-colors',
                    customMinutes ? 'border-togi-violet text-foreground' : 'border-border text-foreground'
                  )}
                />
                <span className="text-xs text-muted-foreground">min</span>
              </div>
            </div>
          </section>

          {/* DUE DATE */}
          <section>
            <p className="text-[10px] font-bold tracking-wider uppercase text-muted-foreground mb-2">Due Date</p>
            <div className="flex items-center gap-2">
              <Popover open={datePopoverOpen} onOpenChange={setDatePopoverOpen}>
                <PopoverTrigger asChild>
                  <button
                    type="button"
                    className={cn(
                      'inline-flex items-center gap-2 pl-2.5 pr-3 py-1.5 rounded-full text-xs border transition-colors',
                      dueDate
                        ? 'border-togi-violet bg-togi-violet/5 text-togi-violet font-medium'
                        : 'border-border text-muted-foreground hover:border-muted-foreground/40'
                    )}
                  >
                    <CalendarIcon className="w-3 h-3" />
                    {dueDate ? format(dueDate, 'MMM d') : 'No due date'}
                  </button>
                </PopoverTrigger>
                <PopoverContent className="w-auto p-0" align="start">
                  <div className="p-2">
                    <DueDatePicker
                      value={dueDate ?? undefined}
                      onChange={(d) => setDueDate(d ?? null)}
                      onClose={() => setDatePopoverOpen(false)}
                    />
                  </div>
                </PopoverContent>
              </Popover>
              {dueDate && (
                <button
                  type="button"
                  onClick={() => setDueDate(null)}
                  className="p-1 text-muted-foreground hover:text-foreground"
                  aria-label="Clear due date"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
          </section>

          {/* NOTES */}
          <section>
            <p className="text-[10px] font-bold tracking-wider uppercase text-muted-foreground mb-2">Notes</p>
            <Textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add notes, links, or any additional context…"
              rows={3}
              className="resize-none text-sm"
            />
          </section>
        </div>

        <div className="flex items-center justify-between px-5 py-3 border-t bg-muted/20">
          <Button variant="ghost" size="sm" onClick={onCancel} disabled={submitting}>
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={handleAccept}
            disabled={submitting || !title.trim()}
            className="gap-2"
          >
            <Check className="w-3.5 h-3.5" />
            {submitting ? 'Saving…' : 'Save & Accept'}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
