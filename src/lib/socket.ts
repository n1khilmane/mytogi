import { io, Socket } from 'socket.io-client';
import { queryClient } from './queryClient';
import { queryKeys } from './queryClient';
import { toast } from 'sonner';
import { refreshAccessToken } from './session';

const SOCKET_URL = import.meta.env.VITE_SOCKET_URL || 'http://localhost:3001';

let socket: Socket | null = null;

export function initializeSocket(token: string): Socket {
  if (socket?.connected) {
    return socket;
  }

  socket = io(SOCKET_URL, {
    // Read the token on every (re)connect: access tokens rotate every few minutes.
    auth: (cb) => cb({ token: localStorage.getItem('auth_token') ?? token }),
    transports: ['websocket'],
    autoConnect: true,
    reconnection: true,
    reconnectionDelay: 1000,
    reconnectionDelayMax: 5000,
    reconnectionAttempts: 5,
  });

  // Connection events
  socket.on('connect', () => {
    console.log('Socket.IO connected');
  });

  socket.on('disconnect', () => {
    console.log('Socket.IO disconnected');
  });

  // The manager gives up after reconnectionAttempts — without this the
  // dashboard silently shows stale data forever (rollout 05 P4).
  socket.io.on('reconnect_failed', () => {
    toast.error('Live updates disconnected', {
      description: 'Showing last-loaded data. Refocus or reload the page to refresh.',
      duration: Infinity,
      id: 'socket-reconnect-failed',
    });
  });
  socket.io.on('reconnect', () => {
    toast.dismiss('socket-reconnect-failed');
  });

  socket.on('connect_error', (error) => {
    console.error('Socket.IO connection error:', error);
    if (error.message === 'Authentication required' || error.message === 'Invalid token') {
      refreshAccessToken().then(
        (fresh) => {
          if (fresh) {
            socket?.connect();
          } else {
            localStorage.removeItem('auth_token');
            localStorage.removeItem('user');
            window.location.href = '/login';
          }
        },
        () => setTimeout(() => socket?.connect(), 5000), // renewal blip: retry, don't log out
      );
    }
  });

  // Task events
  socket.on('task:created', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('task:updated', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('task:deleted', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('tasks:reordered', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('task:escalated', (data: { taskId: string; reason: string }) => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    toast.warning('Task escalated', {
      description: data.reason,
    });
  });

  // Suggestion events (legacy — kept until PR 4 ships)
  socket.on('suggestion:accepted', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('suggestion:dismissed', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
  });

  socket.on('suggestions:reordered', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
  });

  // Commitment events (new pipeline)
  socket.on('commitment:detected', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
  });

  socket.on(
    'commitment:status_changed',
    (data: { id: string; status: string; task_id?: string }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      if (data.status === 'pending' || data.task_id) {
        // Accept flow created a Task
        queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      }
    }
  );

  socket.on('commitment:scored', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
  });

  socket.on('commitments:redetected', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
  });

  // Subtask events
  socket.on('subtask:created', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  socket.on('subtask:updated', () => {
    queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
  });

  // Integration scan events
  socket.on('email:scanned', (data: { emailsProcessed: number; timestamp: string }) => {
    if (data.emailsProcessed > 0) {
      queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      // Counterparty surfaces (dashboard, closures, drafts, review queue) are
      // written by the background scan too — push-invalidate them so those
      // panels no longer rely on remount refetches (rollout 05 P4).
      queryClient.invalidateQueries({ queryKey: queryKeys.counterpartyDashboard });
      queryClient.invalidateQueries({ queryKey: queryKeys.counterpartyClosures });
      queryClient.invalidateQueries({ queryKey: queryKeys.followupDrafts });
      queryClient.invalidateQueries({ queryKey: queryKeys.reviewQueue() });
      toast.info(`Scanned ${data.emailsProcessed} emails`, {
        description: 'New commitments may be available',
      });
    }
  });

  socket.on('meeting:scanned', (data: { meetingsProcessed: number; timestamp: string }) => {
    if (data.meetingsProcessed > 0) {
      queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      toast.info(`Scanned ${data.meetingsProcessed} meetings`, {
        description: 'New commitments may be available',
      });
    }
  });

  socket.on('followups:checked', (data: { tasksEscalated: number; timestamp: string }) => {
    if (data.tasksEscalated > 0) {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      toast.warning(`${data.tasksEscalated} task(s) need attention`);
    }
  });

  return socket;
}

export function disconnectSocket() {
  if (socket) {
    socket.disconnect();
    socket = null;
  }
}
