import { useEffect, useState, useCallback } from 'react';
import { ArrowLeft, MessageSquare, Trash2 } from 'lucide-react';
import { cn } from '@/lib/utils';
import { agentApi, type ChatSession } from '@/lib/agentApi';

interface ChatSessionListProps {
  onSelectSession: (sessionId: string) => void;
  onBack: () => void;
  onSessionDeleted: (sessionId: string) => void;
  onAllDeleted: () => void;
  activeSessionId: string | null;
}

function formatRelativeDate(dateStr: string): string {
  const date = new Date(dateStr);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

export function ChatSessionList({
  onSelectSession,
  onBack,
  onSessionDeleted,
  onAllDeleted,
  activeSessionId,
}: ChatSessionListProps) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmClearAll, setConfirmClearAll] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    agentApi
      .getSessions()
      .then((data) => {
        if (!cancelled) setSessions(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => { cancelled = true; };
  }, []);

  const handleDelete = useCallback(async (e: React.MouseEvent, sessionId: string) => {
    e.stopPropagation();
    try {
      await agentApi.deleteSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      onSessionDeleted(sessionId);
    } catch {
      // silently fail — session may already be gone
    }
  }, [onSessionDeleted]);

  const handleClearAll = useCallback(async () => {
    if (!confirmClearAll) {
      setConfirmClearAll(true);
      return;
    }
    try {
      await agentApi.deleteAllSessions();
      setSessions([]);
      onAllDeleted();
    } catch {
      // silently fail
    } finally {
      setConfirmClearAll(false);
    }
  }, [confirmClearAll, onAllDeleted]);

  return (
    <div className="flex-1 min-h-0 flex flex-col">
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2.5 border-b border-border/40">
        <div className="flex items-center gap-2">
          <button
            onClick={onBack}
            className="flex items-center justify-center h-7 w-7 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
          </button>
          <span className="text-[13px] font-medium">Chat History</span>
        </div>
        {sessions.length > 0 && (
          <button
            onClick={handleClearAll}
            onBlur={() => setConfirmClearAll(false)}
            className={cn(
              'text-[11px] px-2 py-1 rounded-md transition-colors',
              confirmClearAll
                ? 'bg-destructive/10 text-destructive font-medium'
                : 'text-muted-foreground/60 hover:text-destructive hover:bg-destructive/5',
            )}
          >
            {confirmClearAll ? 'Confirm clear all?' : 'Clear all'}
          </button>
        )}
      </div>

      {/* Session list — plain overflow scroll, no Radix ScrollArea */}
      <div className="flex-1 min-h-0 overflow-y-auto">
        {isLoading && (
          <div className="flex items-center justify-center py-12">
            <div className="w-5 h-5 border-2 border-muted-foreground/20 border-t-muted-foreground/60 rounded-full animate-spin" />
          </div>
        )}

        {error && (
          <div className="px-4 py-8 text-center">
            <p className="text-xs text-muted-foreground">{error}</p>
          </div>
        )}

        {!isLoading && !error && sessions.length === 0 && (
          <div className="px-4 py-12 text-center">
            <MessageSquare className="w-8 h-8 text-muted-foreground/30 mx-auto mb-2" />
            <p className="text-xs text-muted-foreground">No conversations yet</p>
          </div>
        )}

        {!isLoading && sessions.length > 0 && (
          <div className="py-1">
            {sessions.map((session) => (
              <div
                key={session.id}
                className={cn(
                  'flex items-center px-4 py-2.5 transition-colors cursor-pointer',
                  'hover:bg-muted/50',
                  session.id === activeSessionId && 'bg-muted/70',
                )}
                onClick={() => onSelectSession(session.id)}
              >
                <MessageSquare className="w-3.5 h-3.5 text-muted-foreground/50 shrink-0 mr-2.5" />
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-medium truncate text-foreground pr-2">
                    {session.title || 'Untitled chat'}
                  </div>
                  <div className="text-[11px] text-muted-foreground/60 mt-0.5">
                    {formatRelativeDate(session.updated_at || session.created_at)}
                  </div>
                </div>
                <button
                  onClick={(e) => handleDelete(e, session.id)}
                  className="flex-none flex items-center justify-center w-7 h-7 rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
