import { useEffect, useRef, useMemo, useCallback } from 'react';
import { useChat } from '@/hooks/useChat';
import { ChatMessageList } from '@/components/agent/ChatMessageList';
import { ChatInput } from '@/components/agent/ChatInput';
import { ArrowRight, AlertTriangle, Mail, BarChart2, ListChecks } from 'lucide-react';
import type { Task } from '@/types/task';

interface TaskChatProps {
  task: Task;
}

const TASK_QUICK_PROMPTS = [
  { icon: AlertTriangle, label: "What's blocking", prompt: "What's blocking this deal?" },
  { icon: Mail, label: 'Draft follow-up', prompt: 'Draft a follow-up email for this deal' },
  { icon: BarChart2, label: 'Deal status', prompt: 'Summarize the deal status' },
  { icon: ListChecks, label: 'Next steps', prompt: 'What should I do next on this task?' },
];

export function TaskChat({ task }: TaskChatProps) {
  const { messages, sessionId, isLoading, error, sendMessage, approveAction, loadSession } =
    useChat();
  const hasRestoredRef = useRef(false);

  // Save session ID to localStorage whenever it changes
  useEffect(() => {
    if (sessionId) {
      localStorage.setItem(`task-chat-${task.id}`, sessionId);
    }
  }, [sessionId, task.id]);

  // Restore session on mount (once per task — task.id change triggers remount via key prop)
  useEffect(() => {
    if (hasRestoredRef.current) return;
    hasRestoredRef.current = true;
    const saved = localStorage.getItem(`task-chat-${task.id}`);
    if (saved) {
      loadSession(saved);
    }
  }, [task.id, loadSession]);

  const chatContext = useMemo(
    () => ({
      active_deal_id: task.dealId ?? undefined,
      active_view: 'task_detail',
    }),
    [task.dealId],
  );

  const handleSend = useCallback(
    (text: string) => {
      const isFirstMessage = messages.length === 0;
      let wireText = text;
      if (isFirstMessage) {
        const subtaskSummary =
          task.subtasks.length > 0 ? task.subtasks.map((s) => s.title).join(', ') : 'none';
        wireText = `[Task: "${task.title}" | Priority: ${task.priority} | Subtasks: ${subtaskSummary}]\n\n${text}`;
      }
      sendMessage(wireText, chatContext);
    },
    [messages.length, task, chatContext, sendMessage],
  );

  const handleApprove = useCallback(
    (actionId: string) => {
      approveAction(actionId, 'approved');
    },
    [approveAction],
  );

  const handleReject = useCallback(
    (actionId: string) => {
      approveAction(actionId, 'rejected');
    },
    [approveAction],
  );

  return (
    <div className="flex flex-col h-full">
      {messages.length === 0 && !isLoading ? (
        <div className="flex-1 min-h-0 flex flex-col justify-end p-3 pb-2">
          <div className="space-y-3">
            <div>
              <p className="text-sm font-medium text-foreground">Ask about this deal</p>
              <p className="text-xs text-muted-foreground mt-0.5">
                I have full context on this task and its deal.
              </p>
            </div>
            <div className="flex flex-col gap-1.5">
              {TASK_QUICK_PROMPTS.map(({ icon: Icon, label, prompt }) => (
                <button
                  key={prompt}
                  onClick={() => handleSend(prompt)}
                  className="group flex items-center gap-2.5 rounded-lg border border-border/60 bg-card/50 px-3 py-2 text-left transition-all hover:border-togi-violet/30 hover:bg-togi-violet/[0.03]"
                >
                  <Icon className="w-3.5 h-3.5 text-muted-foreground group-hover:text-togi-violet transition-colors shrink-0" />
                  <span className="text-xs text-muted-foreground group-hover:text-foreground transition-colors flex-1">
                    {label}
                  </span>
                  <ArrowRight className="w-3 h-3 text-muted-foreground/0 group-hover:text-togi-violet transition-all group-hover:translate-x-0.5" />
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : isLoading && messages.length === 0 ? (
        <div className="flex-1 min-h-0 flex items-center justify-center">
          <div className="flex gap-1">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="w-1.5 h-1.5 rounded-full bg-togi-violet/40 animate-bounce"
                style={{ animationDelay: `${i * 0.15}s` }}
              />
            ))}
          </div>
        </div>
      ) : (
        <ChatMessageList
          messages={messages}
          onApprove={handleApprove}
          onReject={handleReject}
          isLoading={isLoading}
        />
      )}

      {error && <p className="px-3 text-[11px] text-red-500 shrink-0">{error}</p>}

      <ChatInput onSend={handleSend} isLoading={isLoading} />
    </div>
  );
}
