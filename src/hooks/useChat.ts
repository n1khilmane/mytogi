import { useState, useCallback, useRef } from 'react';
import { streamChat, streamApproveAction, agentApi, type SSEEvent } from '@/lib/agentApi';

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'tool';
  content: string;
  toolCalls?: { tool_name: string; tool_args: Record<string, unknown> }[];
  pendingAction?: {
    action_id: string;
    tool_name: string;
    tool_args: Record<string, unknown>;
  };
  isStreaming?: boolean;
}

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const messageIdRef = useRef(0);

  const nextId = () => `msg-${++messageIdRef.current}`;

  const sendMessage = useCallback(
    async (text: string, context?: { active_deal_id?: string; active_view?: string }) => {
      setError(null);
      setIsLoading(true);

      // Add user message (strip internal task reference metadata from display)
      const displayText = text
        .replace(/^\[Task:[^\]]*\]\n\n/, '')
        .replace(/\n\n\[Referenced tasks:\n[\s\S]*?\]$/, '');
      const userMsg: ChatMessage = { id: nextId(), role: 'user', content: displayText };
      setMessages((prev) => [...prev, userMsg]);

      // Prepare streaming assistant message
      const assistantId = nextId();
      setMessages((prev) => [
        ...prev,
        { id: assistantId, role: 'assistant', content: '', isStreaming: true },
      ]);

      try {
        for await (const event of streamChat(text, sessionId, context)) {
          handleSSEEvent(event, assistantId);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to send message');
      } finally {
        // Mark streaming complete
        setMessages((prev) =>
          prev.map((m) => (m.id === assistantId ? { ...m, isStreaming: false } : m)),
        );
        setIsLoading(false);
      }
    },
    [sessionId],
  );

  const approveAction = useCallback(
    async (actionId: string, decision: 'approved' | 'rejected', edits?: Record<string, unknown>) => {
      setIsLoading(true);

      const responseId = nextId();
      setMessages((prev) => [
        ...prev,
        { id: responseId, role: 'assistant', content: '', isStreaming: true },
      ]);

      try {
        for await (const event of streamApproveAction(actionId, decision, edits)) {
          handleSSEEvent(event, responseId);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to process action');
      } finally {
        setMessages((prev) =>
          prev.map((m) => (m.id === responseId ? { ...m, isStreaming: false } : m)),
        );
        setIsLoading(false);
      }
    },
    [],
  );

  const handleSSEEvent = (event: SSEEvent, assistantId: string) => {
    const { event: eventType, data } = event;
    const d = data as Record<string, unknown>;

    switch (eventType) {
      case 'token':
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, content: m.content + (d.content as string || '') }
              : m,
          ),
        );
        break;

      case 'tool_call':
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  toolCalls: [
                    ...(m.toolCalls || []),
                    { tool_name: d.tool_name as string, tool_args: d.tool_args as Record<string, unknown> },
                  ],
                }
              : m,
          ),
        );
        break;

      case 'action_proposed':
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  pendingAction: {
                    action_id: d.action_id as string,
                    tool_name: d.tool_name as string,
                    tool_args: d.tool_args as Record<string, unknown>,
                  },
                }
              : m,
          ),
        );
        break;

      case 'message_end':
        if (d.session_id) {
          setSessionId(d.session_id as string);
        }
        break;

      case 'error':
        setError(d.detail as string);
        break;
    }
  };

  const clearChat = useCallback(() => {
    setMessages([]);
    setSessionId(null);
    setError(null);
  }, []);

  const loadSession = useCallback(async (sid: string) => {
    setError(null);
    setIsLoading(true);
    try {
      const history = await agentApi.getHistory(sid);
      const loaded: ChatMessage[] = history
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .filter((m) => m.content)
        .map((m) => ({
          id: m.id,
          role: m.role as 'user' | 'assistant',
          content: m.content!,
        }));
      setMessages(loaded);
      setSessionId(sid);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load session');
    } finally {
      setIsLoading(false);
    }
  }, []);

  return {
    messages,
    sessionId,
    isLoading,
    error,
    sendMessage,
    approveAction,
    clearChat,
    loadSession,
    setSessionId,
    setMessages,
  };
}
