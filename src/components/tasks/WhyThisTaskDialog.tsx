import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Brain, ExternalLink, Mail, User } from 'lucide-react';
import { Task } from '@/types/task';
import { getPriorityColor, getPriorityLabel } from '@/lib/priorityColor';

interface WhyThisTaskDialogProps {
  task: Task;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

// Strip phrases that the row UI already conveys (Overdue badge / Due date hint).
// Bug 3: brain dialog should not duplicate "Overdue" / "Due date has passed".
function cleanReasoning(raw?: string): string {
  if (!raw) return '';
  return raw
    .replace(/\.?\s*Due date has passed[^.]*\.?/gi, '')
    .replace(/\.?\s*Task is overdue[^.]*\.?/gi, '')
    .replace(/\boverdue\b/gi, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function gmailThreadUrl(threadId: string): string {
  return `https://mail.google.com/mail/u/0/#inbox/${threadId}`;
}

export function WhyThisTaskDialog({ task, open, onOpenChange }: WhyThisTaskDialogProps) {
  const colorHsl = getPriorityColor(task.priority);
  const priorityLabel = getPriorityLabel(task.priority);
  const reasoning = cleanReasoning(task.contextReasoning);
  const hasSource = task.source === 'email' && (task.sourceThreadId || task.sourceSubject || task.sourceSender);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-base">
            <Brain className="w-4 h-4 text-togi-violet" />
            Why this task?
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-4 pt-2">
          {/* Priority chip */}
          <div className="flex items-center gap-2">
            <span
              className="w-2.5 h-2.5 rounded-full"
              style={{ backgroundColor: `hsl(${colorHsl})` }}
            />
            <span className="text-sm font-semibold" style={{ color: `hsl(${colorHsl})` }}>
              {priorityLabel} ({task.priority})
            </span>
          </div>

          {/* AI Reasoning */}
          {reasoning && (
            <div>
              <div className="text-[11px] uppercase tracking-wide text-muted-foreground mb-1">
                AI Reasoning
              </div>
              <p className="text-[13px] leading-relaxed text-foreground">{reasoning}</p>
            </div>
          )}

          {/* Source */}
          {hasSource && (
            <div>
              <div className="text-[11px] uppercase tracking-wide text-muted-foreground mb-1.5">
                Source
              </div>
              <div className="space-y-1.5 text-[12px]">
                {task.sourceSubject && (
                  <div className="flex items-start gap-1.5">
                    <Mail className="w-3.5 h-3.5 text-muted-foreground mt-0.5 shrink-0" />
                    <span className="text-foreground">{task.sourceSubject}</span>
                  </div>
                )}
                {task.sourceSender && (
                  <div className="flex items-start gap-1.5">
                    <User className="w-3.5 h-3.5 text-muted-foreground mt-0.5 shrink-0" />
                    <span className="text-muted-foreground">{task.sourceSender}</span>
                  </div>
                )}
                {task.sourceThreadId && (
                  <a
                    href={gmailThreadUrl(task.sourceThreadId)}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-togi-violet hover:underline"
                  >
                    <ExternalLink className="w-3 h-3" />
                    Open in Gmail
                  </a>
                )}
              </div>
            </div>
          )}

          {!reasoning && !hasSource && (
            <p className="text-[12px] text-muted-foreground italic">
              No reasoning available for this task.
            </p>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
