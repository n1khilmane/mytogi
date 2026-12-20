import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { ArrowUp } from 'lucide-react';
import { cn } from '@/lib/utils';
import { useTasks } from '@/hooks/useApi';
import type { Task } from '@/types/task';

interface ChatInputProps {
  onSend: (message: string) => void;
  isLoading: boolean;
  disabled?: boolean;
}

interface TaskMention {
  taskId: string;
  title: string;
}

const PRIORITY_LABELS: Record<string, string> = {
  P0: '\u{1F534}',
  P1: '\u{1F7E0}',
  P2: '\u{1F7E1}',
  P3: '\u{1F535}',
  P4: '\u26AA',
};

function getPriorityLabel(priority: number): string {
  if (priority >= 80) return PRIORITY_LABELS.P0;
  if (priority >= 60) return PRIORITY_LABELS.P1;
  if (priority >= 40) return PRIORITY_LABELS.P2;
  if (priority >= 20) return PRIORITY_LABELS.P3;
  return PRIORITY_LABELS.P4;
}

export function ChatInput({ onSend, isLoading, disabled }: ChatInputProps) {
  const [value, setValue] = useState('');
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const [mentionStart, setMentionStart] = useState<number>(0);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [taskMentions, setTaskMentions] = useState<TaskMention[]>([]);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const dropdownRef = useRef<HTMLDivElement>(null);

  const { data: tasks } = useTasks();

  // Filter tasks by mention query
  const filteredTasks = useMemo(() => {
    if (mentionQuery === null || !tasks) return [];
    const q = mentionQuery.toLowerCase();
    return tasks
      .filter((t) => t.status !== 'completed')
      .filter((t) => !q || t.title.toLowerCase().includes(q))
      .sort((a, b) => b.priority - a.priority)
      .slice(0, 6);
  }, [mentionQuery, tasks]);

  const showDropdown = mentionQuery !== null && filteredTasks.length > 0;

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = Math.min(textareaRef.current.scrollHeight, 120) + 'px';
    }
  }, [value]);

  // Reset selected index when filtered list changes
  useEffect(() => {
    setSelectedIndex(0);
  }, [filteredTasks.length, mentionQuery]);

  // Detect @ trigger
  const handleChange = useCallback((e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const newValue = e.target.value;
    const cursorPos = e.target.selectionStart ?? newValue.length;
    setValue(newValue);

    // Find the last @ before cursor
    const textBeforeCursor = newValue.slice(0, cursorPos);
    const lastAtIndex = textBeforeCursor.lastIndexOf('@');

    if (lastAtIndex >= 0) {
      const charBefore = lastAtIndex > 0 ? newValue[lastAtIndex - 1] : ' ';
      if (charBefore === ' ' || charBefore === '\n' || lastAtIndex === 0) {
        const query = textBeforeCursor.slice(lastAtIndex + 1);
        if (!query.includes('\n')) {
          setMentionQuery(query);
          setMentionStart(lastAtIndex);
          return;
        }
      }
    }
    setMentionQuery(null);
  }, []);

  const selectTask = useCallback((task: Task) => {
    const before = value.slice(0, mentionStart);
    const cursorPos = textareaRef.current?.selectionStart ?? value.length;
    const after = value.slice(cursorPos);
    const taskRef = `@${task.title}`;
    const newValue = before + taskRef + (after.startsWith(' ') ? after : ' ' + after);
    setValue(newValue);
    setMentionQuery(null);

    // Track this mention with its ID
    setTaskMentions((prev) => {
      // Avoid duplicates
      if (prev.some((m) => m.taskId === task.id)) return prev;
      return [...prev, { taskId: task.id, title: task.title }];
    });

    requestAnimationFrame(() => {
      if (textareaRef.current) {
        const pos = before.length + taskRef.length + 1;
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(pos, pos);
      }
    });
  }, [value, mentionStart]);

  const handleSubmit = useCallback(() => {
    const trimmed = value.trim();
    if (!trimmed || isLoading || disabled) return;

    // Find which mentions are still in the text (user might have deleted some)
    const activeMentions = taskMentions.filter((m) =>
      trimmed.includes(`@${m.title}`)
    );

    // Build the message: if there are task mentions, append context for the agent
    let finalMessage = trimmed;
    if (activeMentions.length > 0) {
      const refs = activeMentions
        .map((m) => `- "${m.title}" (task_id: ${m.taskId})`)
        .join('\n');
      finalMessage = `${trimmed}\n\n[Referenced tasks:\n${refs}]`;
    }

    onSend(finalMessage);
    setValue('');
    setTaskMentions([]);
    setMentionQuery(null);
  }, [value, isLoading, disabled, onSend, taskMentions]);

  const handleKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (showDropdown) {
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        setSelectedIndex((i) => Math.min(i + 1, filteredTasks.length - 1));
        return;
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault();
        setSelectedIndex((i) => Math.max(i - 1, 0));
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        if (filteredTasks[selectedIndex]) {
          selectTask(filteredTasks[selectedIndex]);
        }
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        setMentionQuery(null);
        return;
      }
    }

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  }, [showDropdown, filteredTasks, selectedIndex, selectTask, handleSubmit]);

  const canSend = value.trim().length > 0 && !isLoading && !disabled;

  return (
    <div className="border-t border-border/40 p-3 relative">
      {/* @ Mention Dropdown */}
      {showDropdown && (
        <div
          ref={dropdownRef}
          className={cn(
            'absolute bottom-full left-3 right-3 mb-1',
            'bg-popover border border-border/60 rounded-xl shadow-lg',
            'max-h-[240px] overflow-y-auto',
            'z-50',
          )}
        >
          <div className="px-3 py-1.5 text-[10px] font-medium text-muted-foreground/70 uppercase tracking-wider border-b border-border/40">
            Tasks
          </div>
          {filteredTasks.map((task, i) => (
            <button
              key={task.id}
              className={cn(
                'w-full text-left px-3 py-2 flex items-start gap-2 transition-colors',
                'hover:bg-muted/50',
                i === selectedIndex && 'bg-muted/70',
                i < filteredTasks.length - 1 && 'border-b border-border/20',
              )}
              onMouseDown={(e) => {
                e.preventDefault();
                selectTask(task);
              }}
              onMouseEnter={() => setSelectedIndex(i)}
            >
              <span className="text-xs mt-0.5 shrink-0">{getPriorityLabel(task.priority)}</span>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-medium truncate">{task.title}</div>
                {task.sourceRef && (
                  <div className="text-[11px] text-muted-foreground/70 truncate mt-0.5">
                    {task.source === 'email' ? '\u2709\uFE0F ' : task.source === 'meeting' ? '\u{1F4C5} ' : ''}{task.sourceRef}
                  </div>
                )}
              </div>
              <span className={cn(
                'text-[10px] px-1.5 py-0.5 rounded-full shrink-0 mt-0.5',
                task.status === 'needs-attention' && 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400',
                task.status === 'pending' && 'bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400',
                task.status === 'scheduled' && 'bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-400',
                task.status === 'not-categorized' && 'bg-gray-100 text-gray-600 dark:bg-gray-800 dark:text-gray-400',
              )}>
                {task.status === 'needs-attention' ? 'urgent' :
                 task.status === 'not-categorized' ? 'new' : task.status}
              </span>
            </button>
          ))}
        </div>
      )}

      <div className="flex items-end gap-2">
        <textarea
          ref={textareaRef}
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          placeholder="Ask anything... (@ to mention a task)"
          disabled={isLoading || disabled}
          rows={1}
          className={cn(
            'flex-1 resize-none rounded-xl border border-border/50 bg-muted/30 px-3.5 py-2.5 text-[13px]',
            'placeholder:text-muted-foreground/50 focus:outline-none focus:ring-1 focus:ring-togi-violet/40 focus:border-togi-violet/30',
            'disabled:opacity-50 disabled:cursor-not-allowed',
            'min-h-[38px] max-h-[120px]',
            'transition-shadow',
          )}
        />
        <button
          onClick={handleSubmit}
          disabled={!canSend}
          className={cn(
            'flex items-center justify-center h-[38px] w-[38px] rounded-xl shrink-0 transition-all',
            canSend
              ? 'bg-togi-violet text-white shadow-sm hover:bg-togi-violet/90 active:scale-95'
              : 'bg-muted/50 text-muted-foreground/30 cursor-not-allowed',
          )}
        >
          <ArrowUp className="w-4 h-4" strokeWidth={2.5} />
        </button>
      </div>
      <p className="text-[10px] text-muted-foreground/40 text-center mt-1.5">
        Togi can make mistakes. Review important info.
      </p>
    </div>
  );
}
