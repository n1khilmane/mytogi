import { useCallback, useState } from 'react';
import { X, Plus, Sparkles, History } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { ChatInput } from './ChatInput';
import { ChatMessageList } from './ChatMessageList';
import { ChatSessionList } from './ChatSessionList';
import { useChat } from '@/hooks/useChat';

interface ChatSidebarProps {
  isOpen: boolean;
  onClose: () => void;
}

export function ChatSidebar({ isOpen, onClose }: ChatSidebarProps) {
  const {
    messages,
    sessionId,
    isLoading,
    error,
    sendMessage,
    approveAction,
    clearChat,
    loadSession,
  } = useChat();

  const [showHistory, setShowHistory] = useState(false);

  const handleSend = useCallback(
    (text: string) => {
      sendMessage(text);
    },
    [sendMessage],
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

  const handleQuickPrompt = useCallback(
    (e: React.MouseEvent) => {
      const target = e.target as HTMLElement;
      const prompt = target.closest('[data-quick-prompt]')?.getAttribute('data-quick-prompt');
      if (prompt) handleSend(prompt);
    },
    [handleSend],
  );

  const handleSelectSession = useCallback(
    (sid: string) => {
      loadSession(sid);
      setShowHistory(false);
    },
    [loadSession],
  );

  const handleNewChat = useCallback(() => {
    clearChat();
    setShowHistory(false);
  }, [clearChat]);

  if (!isOpen) return null;

  return (
    <div
      className={cn(
        'fixed top-0 right-0 z-50 h-full w-[380px] flex flex-col',
        'bg-background border-l border-border/60',
        'shadow-[-8px_0_30px_-12px_rgba(0,0,0,0.12)]',
        'dark:shadow-[-8px_0_30px_-12px_rgba(0,0,0,0.4)]',
        'animate-in slide-in-from-right duration-200',
      )}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-4 h-[52px] shrink-0 border-b border-border/40">
        <div className="flex items-center gap-2.5">
          <div className="relative flex h-7 w-7 items-center justify-center">
            <div className="absolute inset-0 rounded-lg bg-gradient-to-br from-togi-violet to-togi-sky opacity-15" />
            <Sparkles className="w-3.5 h-3.5 text-togi-violet" />
          </div>
          <div className="flex flex-col">
            <span className="text-[13px] font-semibold leading-tight tracking-tight">Togi</span>
            <span className="text-[10px] text-muted-foreground leading-tight">Sales Assistant</span>
          </div>
        </div>
        <div className="flex items-center gap-0.5">
          <Button
            variant="ghost"
            size="icon"
            className={cn(
              'h-7 w-7 rounded-md text-muted-foreground hover:text-foreground',
              showHistory && 'bg-muted/70 text-foreground',
            )}
            onClick={() => setShowHistory((v) => !v)}
            title="Chat history"
          >
            <History className="w-3.5 h-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 rounded-md text-muted-foreground hover:text-foreground"
            onClick={handleNewChat}
            title="New conversation"
          >
            <Plus className="w-3.5 h-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className="h-7 w-7 rounded-md text-muted-foreground hover:text-foreground"
            onClick={onClose}
          >
            <X className="w-3.5 h-3.5" />
          </Button>
        </div>
      </div>

      {/* Content: History view or Chat view */}
      {showHistory ? (
        <ChatSessionList
          onSelectSession={handleSelectSession}
          onBack={() => setShowHistory(false)}
          onSessionDeleted={(sid) => {
            // If the deleted session is the active one, clear chat
            if (sid === sessionId) clearChat();
          }}
          onAllDeleted={() => {
            clearChat();
            setShowHistory(false);
          }}
          activeSessionId={sessionId}
        />
      ) : (
        <>
          {/* Messages + Error */}
          <div className="flex-1 min-h-0 flex flex-col" onClick={handleQuickPrompt}>
            {error && (
              <div className="mx-3 mt-2 shrink-0 rounded-lg bg-destructive/8 border border-destructive/15 px-3 py-2 text-xs text-destructive/90">
                {error}
              </div>
            )}
            <ChatMessageList
              messages={messages}
              onApprove={handleApprove}
              onReject={handleReject}
              isLoading={isLoading}
            />
          </div>

          {/* Input */}
          <ChatInput onSend={handleSend} isLoading={isLoading} />
        </>
      )}
    </div>
  );
}
