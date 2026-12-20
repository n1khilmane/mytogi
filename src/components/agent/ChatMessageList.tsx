import { useEffect, useRef } from 'react';
import { ChatBubble } from './ChatBubble';
import { ToolCallIndicator } from './ToolCallIndicator';
import { ActionCard } from './ActionCard';
import type { ChatMessage } from '@/hooks/useChat';
import { ScrollArea } from '@/components/ui/scroll-area';
import { ArrowRight, ListChecks, Mail, CalendarDays } from 'lucide-react';

interface ChatMessageListProps {
  messages: ChatMessage[];
  onApprove: (actionId: string) => void;
  onReject: (actionId: string) => void;
  isLoading: boolean;
}

const QUICK_PROMPTS = [
  {
    icon: ListChecks,
    label: 'Top tasks',
    prompt: 'What are my top tasks?',
  },
  {
    icon: Mail,
    label: 'Draft follow-up',
    prompt: 'Draft a follow-up email',
  },
  {
    icon: CalendarDays,
    label: 'Free slots',
    prompt: 'When am I free this week?',
  },
];

export function ChatMessageList({ messages, onApprove, onReject, isLoading }: ChatMessageListProps) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  if (messages.length === 0) {
    return (
      <div className="flex-1 min-h-0 flex flex-col justify-end p-4 pb-2">
        <div className="space-y-3">
          <div>
            <p className="text-sm font-medium text-foreground">How can I help?</p>
            <p className="text-xs text-muted-foreground mt-0.5">
              Deals, tasks, emails, calendar — ask me anything.
            </p>
          </div>
          <div className="flex flex-col gap-1.5">
            {QUICK_PROMPTS.map(({ icon: Icon, label, prompt }) => (
              <button
                key={prompt}
                data-quick-prompt={prompt}
                className="group flex items-center gap-2.5 rounded-lg border border-border/60 bg-card/50 px-3 py-2 text-left transition-all hover:border-togi-violet/30 hover:bg-togi-violet/[0.03]"
              >
                <Icon className="w-3.5 h-3.5 text-muted-foreground group-hover:text-togi-violet transition-colors shrink-0" />
                <span className="text-xs text-muted-foreground group-hover:text-foreground transition-colors flex-1">{label}</span>
                <ArrowRight className="w-3 h-3 text-muted-foreground/0 group-hover:text-togi-violet transition-all translate-x-0 group-hover:translate-x-0.5" />
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <ScrollArea className="flex-1 min-h-0 overflow-x-hidden">
      <div className="space-y-1 py-3 overflow-hidden">
        {messages.map((msg) => (
          <div key={msg.id}>
            {/* Tool call indicators */}
            {msg.toolCalls?.map((tc, i) => (
              <ToolCallIndicator key={`${msg.id}-tc-${i}`} toolName={tc.tool_name} />
            ))}

            {/* Message bubble */}
            {msg.content && (
              <ChatBubble
                role={msg.role}
                content={msg.content}
                isStreaming={msg.isStreaming}
              />
            )}

            {/* Action card for approval */}
            {msg.pendingAction && (
              <ActionCard
                actionId={msg.pendingAction.action_id}
                toolName={msg.pendingAction.tool_name}
                toolArgs={msg.pendingAction.tool_args}
                onApprove={onApprove}
                onReject={onReject}
                isLoading={isLoading}
              />
            )}
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
    </ScrollArea>
  );
}
