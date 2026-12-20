import { useState, useEffect } from 'react';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';
import type { DismissCommitmentPayload } from '@/lib/api';

const REASONS: { value: string; label: string }[] = [
  { value: 'not_a_commitment', label: 'Not a commitment' },
  { value: 'already_done', label: 'Already done' },
  { value: 'not_mine', label: 'Not mine (wrong owner)' },
  { value: 'too_vague', label: 'Too vague' },
  { value: 'low_priority', label: 'Low priority' },
  { value: 'wrong_due_date', label: 'Wrong due date' },
  { value: 'duplicate', label: 'Duplicate' },
  { value: 'no_dev_attention', label: 'Just clearing it — nothing to fix' },
  { value: 'other', label: 'Other' },
];

interface Props {
  open: boolean;
  suggestionTitle: string;
  onCancel: () => void;
  onSubmit: (payload?: DismissCommitmentPayload) => void | Promise<void>;
}

export function DismissReasonDialog({ open, suggestionTitle, onCancel, onSubmit }: Props) {
  const [reason, setReason] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) {
      setReason(null);
      setText('');
      setSubmitting(false);
    }
  }, [open]);

  async function handleSubmit() {
    if (submitting) return;
    setSubmitting(true);
    try {
      await onSubmit({
        reasonCategory: reason ?? undefined,
        reasonText: text.trim() || undefined,
      });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSkip() {
    if (submitting) return;
    setSubmitting(true);
    try {
      await onSubmit(undefined);
    } finally {
      setSubmitting(false);
    }
  }

  const truncatedTitle = suggestionTitle.length > 80 ? `${suggestionTitle.slice(0, 80)}…` : suggestionTitle;

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Why dismiss?</DialogTitle>
          <DialogDescription className="text-xs">{truncatedTitle}</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-1 mt-1">
          {REASONS.map((r) => {
            const active = reason === r.value;
            return (
              <button
                key={r.value}
                type="button"
                onClick={() => setReason(r.value)}
                className={cn(
                  'flex items-center gap-2 px-3 py-2 rounded-md text-sm text-left transition-colors',
                  active
                    ? 'bg-togi-violet/10 border border-togi-violet/40 text-foreground'
                    : 'hover:bg-muted border border-transparent text-foreground'
                )}
              >
                <span
                  className={cn(
                    'w-3.5 h-3.5 rounded-full border-2 shrink-0',
                    active ? 'border-togi-violet bg-togi-violet' : 'border-muted-foreground/40'
                  )}
                />
                {r.label}
              </button>
            );
          })}
        </div>

        <div className="mt-2">
          <Textarea
            value={text}
            onChange={(e) => setText(e.target.value.slice(0, 500))}
            placeholder="Optional: what went wrong?"
            rows={2}
            className="resize-none text-sm"
          />
          <p className="text-[10px] text-muted-foreground text-right mt-1">{text.length}/500</p>
        </div>

        <div className="flex justify-end gap-2 mt-2">
          <Button variant="outline" size="sm" onClick={handleSkip} disabled={submitting}>
            Skip
          </Button>
          <Button
            size="sm"
            onClick={handleSubmit}
            disabled={submitting}
            className={cn(reason ? '' : 'opacity-60')}
          >
            {submitting ? 'Dismissing…' : 'Dismiss'}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
