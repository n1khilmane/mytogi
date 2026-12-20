import { useState, useRef, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Users } from 'lucide-react';
import { BlockerInfo, Task } from '@/types/task';
import {
  parseBlockerText,
  getAvatarColor,
  formatPendingDuration,
  getPendingDurationColor,
  getPendingDurationOpacity,
} from '@/lib/blockerUtils';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
  TooltipProvider,
} from '@/components/ui/tooltip';

interface BlockerLineProps {
  task: Task;
  onUpdateBlocker: (blocker: BlockerInfo | undefined) => void;
  showPrompt?: boolean;
  onPromptDone?: () => void;
}

export function BlockerLine({ task, onUpdateBlocker, showPrompt, onPromptDone }: BlockerLineProps) {
  const [isEditing, setIsEditing] = useState(false);
  const [inputValue, setInputValue] = useState(task.blocker?.text || '');
  const inputRef = useRef<HTMLInputElement>(null);

  // Show prompt when card first enters pending
  useEffect(() => {
    if (showPrompt && !task.blocker) {
      setIsEditing(true);
      setInputValue('');
    }
  }, [showPrompt, task.blocker]);

  useEffect(() => {
    if (isEditing && inputRef.current) {
      // Slight delay to let animation complete
      const t = setTimeout(() => inputRef.current?.focus(), 80);
      return () => clearTimeout(t);
    }
  }, [isEditing]);

  const handleConfirm = () => {
    const text = inputValue.trim();
    setIsEditing(false);
    onPromptDone?.();

    if (text) {
      const parsed = parseBlockerText(text);
      onUpdateBlocker({
        text,
        personName: parsed.personName,
        personInitials: parsed.personInitials,
        setAt: task.blocker?.setAt || new Date(),
      });
    } else {
      onUpdateBlocker(undefined);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      handleConfirm();
    } else if (e.key === 'Escape') {
      setIsEditing(false);
      setInputValue(task.blocker?.text || '');
      onPromptDone?.();
    }
  };

  const pendingSince = task.pendingSince || task.blocker?.setAt;
  const blocker = task.blocker;
  const hasPerson = blocker?.personInitials;
  const avatarColor = blocker?.personName ? getAvatarColor(blocker.personName) : '220 15% 50%';

  return (
    <AnimatePresence mode="wait">
      {isEditing ? (
        <motion.div
          key="editing"
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: 'auto' }}
          exit={{ opacity: 0, height: 0 }}
          transition={{ duration: 0.18, ease: [0.25, 1, 0.5, 1] }}
          className="mt-1.5 ml-[22px] pl-3"
        >
          <input
            ref={inputRef}
            type="text"
            value={inputValue}
            onChange={(e) => setInputValue(e.target.value)}
            onKeyDown={handleKeyDown}
            onBlur={handleConfirm}
            placeholder="What are you waiting on, and from whom?"
            className="w-full text-xs bg-transparent border-b border-border/60 focus:border-muted-foreground/40 outline-none py-1 text-foreground placeholder:text-muted-foreground/50 transition-colors"
          />
        </motion.div>
      ) : blocker?.text ? (
        <motion.div
          key="display"
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: 'auto' }}
          exit={{ opacity: 0, height: 0 }}
          transition={{ duration: 0.18, ease: [0.25, 1, 0.5, 1] }}
          className="mt-1.5 ml-[22px] pl-3 flex items-center gap-2 cursor-text"
          onClick={(e) => {
            e.stopPropagation();
            setIsEditing(true);
            setInputValue(blocker.text);
          }}
        >
          {/* Initials circle */}
          <TooltipProvider delayDuration={200}>
            <Tooltip>
              <TooltipTrigger asChild>
                <div
                  className="flex-shrink-0 w-[24px] h-[24px] rounded-full flex items-center justify-center"
                  style={{ backgroundColor: `hsl(${avatarColor})` }}
                >
                  {hasPerson ? (
                    <span className="text-[10px] font-medium text-white leading-none">
                      {blocker.personInitials}
                    </span>
                  ) : (
                    <Users className="w-3 h-3 text-white/80" />
                  )}
                </div>
              </TooltipTrigger>
              {blocker.personName && (
                <TooltipContent side="top" className="text-xs">
                  {blocker.personName}
                </TooltipContent>
              )}
            </Tooltip>
          </TooltipProvider>

          {/* Blocker text */}
          <span className="text-xs text-muted-foreground leading-snug">
            <span className="text-foreground/70">Waiting on</span>{' '}
            {blocker.personName ? (
              <>
                <span className="font-medium text-foreground/80">{blocker.personName}</span>
                {blocker.text.toLowerCase().replace(blocker.personName.toLowerCase(), '').trim() && (
                  <span> — {blocker.text.replace(new RegExp(blocker.personName, 'i'), '').replace(/^[\s,\-—·]+|[\s,\-—·]+$/g, '').trim() || blocker.text}</span>
                )}
              </>
            ) : (
              <span>{blocker.text}</span>
            )}
          </span>

          {/* Time in pending */}
          {pendingSince && (
            <>
              <span className="text-muted-foreground/30 text-xs">·</span>
              <span
                className="text-xs font-medium whitespace-nowrap"
                style={{
                  color: `hsl(${getPendingDurationColor(pendingSince)})`,
                  opacity: getPendingDurationOpacity(pendingSince),
                }}
              >
                {formatPendingDuration(pendingSince)}
              </span>
            </>
          )}
        </motion.div>
      ) : (
        <motion.div
          key="empty"
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: 'auto' }}
          exit={{ opacity: 0, height: 0 }}
          transition={{ duration: 0.18, ease: [0.25, 1, 0.5, 1] }}
          className="mt-1.5 ml-[22px] pl-3 flex items-center gap-2 cursor-text"
          onClick={(e) => {
            e.stopPropagation();
            setIsEditing(true);
            setInputValue('');
          }}
        >
          <span className="text-xs text-muted-foreground/40 italic">
            No blocker specified
          </span>
          {pendingSince && (
            <>
              <span className="text-muted-foreground/20 text-xs">·</span>
              <span
                className="text-xs font-medium whitespace-nowrap"
                style={{
                  color: `hsl(${getPendingDurationColor(pendingSince)})`,
                  opacity: getPendingDurationOpacity(pendingSince),
                }}
              >
                {formatPendingDuration(pendingSince)}
              </span>
            </>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
