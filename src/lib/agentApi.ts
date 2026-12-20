/**
 * Agent API client for chat service (port 3002).
 * Reuses JWT from AuthContext via localStorage.
 */

import { refreshAccessToken } from './session';

const AGENT_BASE_URL = import.meta.env.VITE_AGENT_URL || 'http://localhost:3002';

function getAuthHeaders(): Record<string, string> {
  const token = localStorage.getItem('auth_token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** fetch with the current access token; on 401 renew the session once and retry. */
async function authedFetch(url: string, init: RequestInit): Promise<Response> {
  const send = () => fetch(url, { ...init, headers: { ...(init.headers as Record<string, string>), ...getAuthHeaders() } });
  const response = await send();
  if (response.status !== 401) return response;
  const fresh = await refreshAccessToken().catch(() => null); // blip: surface the 401 as-is
  return fresh ? send() : response;
}

// --- SSE Streaming ---

export interface SSEEvent {
  event: string;
  data: unknown;
}

export async function* streamChat(
  message: string,
  sessionId: string | null,
  context?: { active_deal_id?: string; active_view?: string },
): AsyncGenerator<SSEEvent> {
  const response = await authedFetch(`${AGENT_BASE_URL}/api/chat/message`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      message,
      session_id: sessionId,
      context: context || {},
    }),
  });

  if (!response.ok) {
    throw new Error(`Agent API error: ${response.status}`);
  }

  const reader = response.body?.getReader();
  if (!reader) throw new Error('No response body');

  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    let currentEvent = '';
    for (const line of lines) {
      if (line.startsWith('event: ')) {
        currentEvent = line.slice(7).trim();
      } else if (line.startsWith('data: ')) {
        const dataStr = line.slice(6);
        try {
          const data = JSON.parse(dataStr);
          yield { event: currentEvent || 'message', data };
        } catch {
          yield { event: currentEvent || 'message', data: dataStr };
        }
      }
    }
  }
}

export async function* streamApproveAction(
  actionId: string,
  decision: 'approved' | 'rejected' | 'edited',
  edits?: Record<string, unknown>,
): AsyncGenerator<SSEEvent> {
  const response = await authedFetch(`${AGENT_BASE_URL}/api/chat/approve-action`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      action_id: actionId,
      decision,
      edits: edits || null,
    }),
  });

  if (!response.ok) {
    throw new Error(`Agent API error: ${response.status}`);
  }

  const reader = response.body?.getReader();
  if (!reader) throw new Error('No response body');

  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';

    let currentEvent = '';
    for (const line of lines) {
      if (line.startsWith('event: ')) {
        currentEvent = line.slice(7).trim();
      } else if (line.startsWith('data: ')) {
        try {
          yield { event: currentEvent || 'message', data: JSON.parse(line.slice(6)) };
        } catch {
          // skip malformed
        }
      }
    }
  }
}

// --- REST Endpoints ---

export interface ChatSession {
  id: string;
  title: string | null;
  deal_id: string | null;
  created_at: string;
  updated_at: string;
}

interface ChatMessage {
  id: string;
  session_id: string;
  role: 'user' | 'assistant' | 'system' | 'tool';
  content: string | null;
  tool_calls?: unknown[];
  tool_name?: string;
  metadata?: Record<string, unknown>;
  created_at: string;
}

interface PendingAction {
  id: string;
  session_id: string;
  tool_name: string;
  tool_args: Record<string, unknown>;
  status: string;
  created_at: string;
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await authedFetch(`${AGENT_BASE_URL}${path}`, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...init?.headers,
    },
  });
  if (!resp.ok) throw new Error(`Agent API error: ${resp.status}`);
  return resp.json();
}

export const agentApi = {
  getSessions: () => fetchJson<ChatSession[]>('/api/chat/sessions'),

  getHistory: (sessionId: string, limit = 50) =>
    fetchJson<ChatMessage[]>(`/api/chat/history?session_id=${sessionId}&limit=${limit}`),

  getPendingActions: () => fetchJson<PendingAction[]>('/api/chat/pending-actions'),

  deleteSession: (sessionId: string) =>
    fetchJson<{ status: string }>(`/api/chat/sessions/${sessionId}`, { method: 'DELETE' }),

  deleteAllSessions: () =>
    fetchJson<{ status: string; count: number }>('/api/chat/sessions', { method: 'DELETE' }),
};
