import { motion } from 'framer-motion';
import { MessageSquareWarning } from 'lucide-react';
import { Task } from '@/types/task';
import { Button } from '@/components/ui/button';

interface PendingNudgeProps {
  task: Task;
  onSnooze?: () => void;
  onDismiss?: () => void;
}

export function PendingNudge({ task, onSnooze, onDismiss }: PendingNudgeProps) {
  const pendingSince = task.pendingSince || task.blocker?.setAt;
  if (!pendingSince) return null;

  const days = Math.floor((Date.now() - pendingSince.getTime()) / (1000 * 60 * 60 * 24));
  if (days < 3) return null;

  const personName = task.blocker?.personName || 'someone';

  return (
    <motion.div
      initial={{ opacity: 0, height: 0 }}
      animate={{ opacity: 1, height: 'auto' }}
      exit={{ opacity: 0, height: 0 }}
      transition={{ duration: 0.2, ease: [0.25, 1, 0.5, 1] }}
      className="mt-1.5 ml-[22px] pl-3"
    >
      <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-md bg-[hsl(var(--togi-amber)/0.08)] border border-[hsl(var(--togi-amber)/0.2)]">
        <MessageSquareWarning className="w-3.5 h-3.5 text-[hsl(var(--togi-amber))] flex-shrink-0" />
        <span className="text-[11px] text-foreground/70 leading-snug flex-1">
          Waiting on {personName} for {days} days. Want to follow up?
        </span>
        <div className="flex items-center gap-1 flex-shrink-0">
          {onSnooze && (
            <Button
              variant="ghost"
              size="sm"
              className="h-5 px-1.5 text-[10px] text-muted-foreground hover:text-foreground"
              onClick={(e) => { e.stopPropagation(); onSnooze(); }}
            >
              Snooze 2d
            </Button>
          )}
          {onDismiss && (
            <Button
              variant="ghost"
              size="sm"
              className="h-5 px-1.5 text-[10px] text-muted-foreground hover:text-foreground"
              onClick={(e) => { e.stopPropagation(); onDismiss(); }}
            >
              Dismiss
            </Button>
          )}
        </div>
      </div>
    </motion.div>
  );
}
