import { useState, useEffect, useRef, useCallback } from 'react';
import { Send, AlertTriangle, Mail, BarChart2, FileSearch, Loader2, Wrench } from 'lucide-react';
import { sendChatMessage } from '../lib/api';
import type { SSEStream, ChatContext } from '../lib/api';
import { CHAT_RETENTION_MS, chatSessionKey, pruneExpiredChatSessions } from '../lib/storage';

const TOGI_PURPLE = '#6D28D9';

interface Message {
  role: 'user' | 'assistant';
  content: string;
  toolCalls?: Array<{ tool_name: string; tool_args?: any }>;
}

interface Props {
  messageId: string | null;
  dealId?: string | null;
  emailSubject?: string;
}

const QUICK_PROMPTS = [
  { icon: FileSearch, label: 'Summarize thread', prompt: 'Summarize this email thread and what was discussed' },
  { icon: Mail, label: 'Draft reply', prompt: 'Draft a reply to this email' },
  { icon: AlertTriangle, label: "What's being asked", prompt: "What is being asked or requested in this email?" },
  { icon: BarChart2, label: 'Deal status', prompt: 'What is the current status of this deal?' },
];

export function ChatPanel({ messageId, dealId, emailSubject }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const activeStreamRef = useRef<SSEStream | null>(null);

  // Load persisted session
  useEffect(() => {
    if (!messageId) return;
    const key = chatSessionKey(messageId);
    pruneExpiredChatSessions().catch(() => {});
    chrome.storage.local.get(key, (result) => {
      const saved = result[key];
      if (saved && typeof saved.savedAt === 'number' && Date.now() - saved.savedAt <= CHAT_RETENTION_MS) {
        setSessionId(saved.sessionId ?? null);
        setMessages(saved.messages ?? []);
      } else {
        setSessionId(null);
        setMessages([]);
      }
    });
    return () => {
      activeStreamRef.current?.abort();
    };
  }, [messageId]);

  // Persist session
  useEffect(() => {
    if (!messageId) return;
    if (messages.length === 0 && !sessionId) return;
    chrome.storage.local.set({ [chatSessionKey(messageId)]: { sessionId, messages, savedAt: Date.now() } });
  }, [messageId, sessionId, messages]);

  // Auto-scroll
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSend = useCallback((text: string) => {
    if (!text.trim() || streaming) return;
    setError(null);

    // Add context prefix on first message so agent knows which email/thread
    let wireText = text;
    if (messages.length === 0) {
      const parts: string[] = [];
      if (emailSubject) parts.push(`Subject: "${emailSubject}"`);
      if (messageId) parts.push(`Gmail Message ID: ${messageId}`);
      if (parts.length > 0) {
        wireText = `[Current email — ${parts.join(' | ')}]\n\nUse get_thread_summary or get_email_thread to retrieve this thread's content before answering.\n\n${text}`;
      }
    }

    // Optimistic user message
    const userMsg: Message = { role: 'user', content: text };
    const assistantMsg: Message = { role: 'assistant', content: '', toolCalls: [] };
    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setInput('');
    setStreaming(true);

    const context: ChatContext = {
      active_deal_id: dealId ?? undefined,
      active_view: 'gmail_extension',
      email_subject: emailSubject,
      gmail_message_id: messageId ?? undefined,
    };

    const stream = sendChatMessage(wireText, sessionId, context);
    activeStreamRef.current = stream;

    stream.onEvent((event, data) => {
      try {
        const parsed = JSON.parse(data);

        if (event === 'token') {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last?.role === 'assistant') {
              updated[updated.length - 1] = { ...last, content: last.content + (parsed.content ?? '') };
            }
            return updated;
          });
        } else if (event === 'tool_call') {
          setMessages((prev) => {
            const updated = [...prev];
            const last = updated[updated.length - 1];
            if (last?.role === 'assistant') {
              const calls = [...(last.toolCalls ?? []), { tool_name: parsed.tool_name, tool_args: parsed.tool_args }];
              updated[updated.length - 1] = { ...last, toolCalls: calls };
            }
            return updated;
          });
        } else if (event === 'message_end') {
          if (parsed.session_id) setSessionId(parsed.session_id);
        } else if (event === 'error') {
          setError(parsed.detail ?? 'An error occurred');
        }
      } catch {
        // Ignore unparseable events
      }
    });

    stream.onEnd(() => {
      setStreaming(false);
      activeStreamRef.current = null;
    });

    stream.onError((err) => {
      setError(err);
      setStreaming(false);
      activeStreamRef.current = null;
    });
  }, [streaming, sessionId, messages.length, dealId, emailSubject]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend(input);
    }
  };

  // Auto-resize textarea
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = Math.min(el.scrollHeight, 120) + 'px';
  }, [input]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
      {/* Messages area */}
      <div
        style={{
          flex: 1,
          overflowY: 'auto',
          padding: '12px',
          scrollbarWidth: 'thin',
          scrollbarColor: 'rgba(0,0,0,0.12) transparent',
        }}
      >
        {messages.length === 0 ? (
          /* Quick prompts */
          <div style={{ padding: '24px 4px' }}>
            <h3 style={{ fontSize: 14, fontWeight: 600, color: '#1F2937', margin: '0 0 4px' }}>
              Ask about this email
            </h3>
            <p style={{ fontSize: 12, color: '#9CA3AF', margin: '0 0 16px' }}>
              I have full context on this email and its deal.
            </p>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {QUICK_PROMPTS.map((qp) => (
                <button
                  key={qp.label}
                  onClick={() => handleSend(qp.prompt)}
                  disabled={streaming}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '10px 12px',
                    background: 'white',
                    border: '1px solid rgba(0,0,0,0.08)',
                    borderRadius: 8,
                    cursor: 'pointer',
                    fontSize: 13,
                    color: '#374151',
                    textAlign: 'left',
                    transition: 'border-color 0.15s',
                  }}
                  onMouseEnter={(e) => {
                    (e.currentTarget as HTMLElement).style.borderColor = 'rgba(109,40,217,0.3)';
                  }}
                  onMouseLeave={(e) => {
                    (e.currentTarget as HTMLElement).style.borderColor = 'rgba(0,0,0,0.08)';
                  }}
                >
                  <qp.icon style={{ width: 16, height: 16, color: '#9CA3AF', flexShrink: 0 }} />
                  {qp.label}
                </button>
              ))}
            </div>
          </div>
        ) : (
          /* Message list */
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {messages.map((msg, i) => (
              <div key={i}>
                {/* Tool call indicators */}
                {msg.role === 'assistant' && msg.toolCalls && msg.toolCalls.length > 0 && (
                  <div style={{ marginBottom: 6 }}>
                    {msg.toolCalls.map((tc, j) => (
                      <div
                        key={j}
                        style={{
                          display: 'flex',
                          alignItems: 'center',
                          gap: 6,
                          fontSize: 11,
                          color: '#9CA3AF',
                          padding: '3px 0',
                        }}
                      >
                        <Wrench style={{ width: 12, height: 12 }} />
                        <span>{tc.tool_name.replace(/_/g, ' ')}</span>
                      </div>
                    ))}
                  </div>
                )}
                {/* Message bubble */}
                {(msg.content || msg.role === 'user') && (
                  <div
                    style={{
                      padding: '8px 12px',
                      borderRadius: 10,
                      fontSize: 13,
                      lineHeight: 1.5,
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                      ...(msg.role === 'user'
                        ? {
                            background: TOGI_PURPLE,
                            color: 'white',
                            marginLeft: 32,
                            borderBottomRightRadius: 4,
                          }
                        : {
                            background: 'white',
                            color: '#1F2937',
                            marginRight: 32,
                            borderBottomLeftRadius: 4,
                            border: '1px solid rgba(0,0,0,0.06)',
                          }),
                    }}
                  >
                    {msg.content}
                    {msg.role === 'assistant' && streaming && i === messages.length - 1 && !msg.content && (
                      <Loader2
                        style={{
                          width: 14,
                          height: 14,
                          color: '#9CA3AF',
                          animation: 'spin 1s linear infinite',
                        }}
                      />
                    )}
                  </div>
                )}
              </div>
            ))}
            <div ref={messagesEndRef} />
          </div>
        )}

        {error && (
          <div
            style={{
              fontSize: 12,
              color: '#EF4444',
              padding: '8px 12px',
              background: '#FEF2F2',
              borderRadius: 8,
              marginTop: 8,
            }}
          >
            {error}
          </div>
        )}
      </div>

      {/* Input area */}
      <div
        style={{
          padding: '8px 12px 12px',
          borderTop: '1px solid rgba(0,0,0,0.06)',
          background: 'rgba(250,249,247,0.97)',
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'flex-end',
            gap: 8,
            background: 'white',
            border: '1px solid rgba(0,0,0,0.1)',
            borderRadius: 10,
            padding: '6px 8px 6px 12px',
          }}
        >
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="Ask anything..."
            disabled={streaming}
            rows={1}
            style={{
              flex: 1,
              border: 'none',
              outline: 'none',
              resize: 'none',
              fontSize: 13,
              lineHeight: 1.4,
              background: 'transparent',
              color: '#1F2937',
              minHeight: 20,
              maxHeight: 120,
              fontFamily: 'inherit',
            }}
          />
          <button
            onClick={() => handleSend(input)}
            disabled={!input.trim() || streaming}
            style={{
              background: input.trim() && !streaming ? TOGI_PURPLE : '#E5E7EB',
              color: 'white',
              border: 'none',
              borderRadius: 8,
              width: 28,
              height: 28,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              cursor: input.trim() && !streaming ? 'pointer' : 'default',
              flexShrink: 0,
              transition: 'background 0.15s',
            }}
          >
            <Send style={{ width: 14, height: 14 }} />
          </button>
        </div>
        <p style={{ fontSize: 10, color: '#D1D5DB', textAlign: 'center', marginTop: 4, marginBottom: 0 }}>
          Togi can make mistakes. Review important info.
        </p>
      </div>
    </div>
  );
}
