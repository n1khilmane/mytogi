import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios';
import { toast } from 'sonner';
import { refreshAccessToken } from './session';

// API base URL - use environment variable or default to localhost
const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:3001';

// Create axios instance
export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 30000, // 30 seconds
  // Login/register/refresh set or read the HttpOnly session cookie (cross-origin in local dev).
  withCredentials: true,
});

// Request interceptor - add auth token
apiClient.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('auth_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Requests whose 401 means "bad credentials", not "access token expired".
const NO_REFRESH = new Set(['/api/auth/refresh', '/api/auth/login', '/api/auth/register']);
// Sign-in forms: their 4xx is shown inline by the page (wrong password, weak password, unverified email).
const AUTH_FORMS = new Set(['/api/auth/login', '/api/auth/register', '/api/auth/resend-verification', '/api/auth/verify-email']);

// Response interceptor - handle errors
apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError<{ error?: string; message?: string; detail?: string | { msg: string }[] }>) => {
    // Expired access token: renew once from the session cookie and replay the request.
    const original = error.config as (InternalAxiosRequestConfig & { _retried?: boolean }) | undefined;
    if (error.response?.status === 401 && original && !original._retried && !NO_REFRESH.has(original.url ?? '')) {
      original._retried = true;
      let token: string | null;
      try {
        token = await refreshAccessToken();
      } catch {
        return Promise.reject(error); // renewal hit a blip (429/5xx/offline): keep the session
      }
      if (token) {
        original.headers.Authorization = `Bearer ${token}`;
        return apiClient(original);
      }
    }

    // FastAPI returns its human-readable reason in `detail` — read it FIRST so a 400
    // (e.g. "Merge requires all commitments to share the same counterparty") surfaces
    // instead of the generic "Request failed with status code 400".
    const detail = error.response?.data?.detail;
    const message =
      // 422 validation errors arrive as a list ("Value error, <our message>"): show the messages.
      (Array.isArray(detail) ? detail.map((d) => d.msg.replace(/^Value error, /, '')).join(' ') : detail) ||
      error.response?.data?.error ||
      error.response?.data?.message ||
      error.message;

    if (error.response && AUTH_FORMS.has(error.config?.url ?? '') && error.response.status < 500
        && error.response.status !== 429) {
      // Not a "session expired": the form shows the reason. 'email_not_verified' has its own UI.
      if (detail !== 'email_not_verified') toast.error(message || 'Something went wrong.');
      return Promise.reject(error);
    }

    // Handle specific error codes
    if (error.response?.status === 401) {
      localStorage.removeItem('auth_token');
      localStorage.removeItem('user');
      window.location.href = '/login';
      toast.error('Session expired. Please login again.');
    } else if (error.response?.status === 403) {
      toast.error('You do not have permission to perform this action.');
    } else if (error.response?.status === 404) {
      toast.error('Resource not found.');
    } else if (error.response?.status === 429) {
      toast.error('Too many requests. Please try again later.');
    } else if (error.response?.status && error.response.status >= 500) {
      toast.error('Server error. Please try again later.');
    } else {
      toast.error(message || 'Something went wrong.');
    }

    return Promise.reject(error);
  }
);

// Backend Types (prefixed with "Backend" to avoid collision with UI types in @/types/task.ts)
export interface User {
  id: string;
  email: string;
  name: string | null;
  role: string;
  hasGoogleConnected: boolean;
  /** false for Google-only accounts (delete asks for a typed phrase instead of a password). */
  hasPassword?: boolean;
  /** Default due for waiting-ons: null=unset (→7d), 0=off (N/A), N=N days. */
  waitingOnDefaultDueDays?: number | null;
  /** Analytics load chart capacity, hours per working day: null = default 6. */
  dailyCapacityHours?: number | null;
}

export interface BackendTask {
  id: string;
  userId: string;
  title: string;
  description: string | null;
  priority: number;
  status: 'needs_attention' | 'scheduled' | 'pending' | 'not_categorized' | 'completed';
  estimatedMinutes: number | null;
  dueDate: string | null;
  reminderDate: string | null;
  completedAt: string | null;
  source: string | null;
  sourceRef: string | null;
  sourceId: string | null;
  notes: string | null;
  contextReasoning: string | null;
  dealId: string | null;
  dealValue: number | null;
  dealStage: string | null;
  link?: string | null;
  linkLabel?: string | null;
  category?: string | null;
  position: number;
  agendaOrder?: number | null;
  parentId: string | null;
  childPosition: number;
  createdAt: string;
  updatedAt: string;
  subtasks: BackendSubTask[];
  sourceThreadId?: string | null;
  sourceSender?: string | null;
  sourceSubject?: string | null;
  // Awaiting / pending metadata (persisted in Task.flags JSONB)
  pendingSince?: string | null;
  blocker?: {
    text: string;
    personName?: string | null;
    personInitials?: string | null;
    setAt: string;
  } | null;
  awaitingParty?: 'internal' | 'external' | null;
  // Follow-up state hydrated from the linked commitment (pending tasks only)
  followUpsSent?: number | null;
  followUpDraftReady?: boolean | null;
  /** Soft estimated due (cadence default) when no explicit deadline — display/sort only. */
  inferredDueDate?: string | null;
  /** Waiting-on merge compatibility bucket (pending tasks). Same non-null value = mergeable. */
  mergeKey?: string | null;
  /** Composition (pending tasks): constituent sub-actions when the linked commitment is
   *  composed/merged — lets the UI render one waiting-on covering N sub-actions. */
  compositionOrigin?: 'single_atomic' | 'composed' | 'manual_merge' | null;
  atomicRecord?: Array<Record<string, unknown>> | null;
  commitmentId?: string | null;
}

export interface BackendSubTask {
  id: string;
  taskId: string;
  title: string;
  completed: boolean;
  createdAt: string;
}

export interface BackendAISuggestion {
  id: string;
  userId: string;
  title: string;
  description: string | null;
  suggestedPriority: number;
  suggestedStatus: string | null;
  estimatedMinutes: number | null;
  suggestedDueDate: string | null;
  source: string | null;
  sourceRef: string | null;
  sourceId: string | null;
  isQuickTask: boolean;
  dealId: string | null;
  dealValue: number | null;
  dealStage: string | null;
  createdAt: string;
  acceptedAt: string | null;
  dismissedAt: string | null;
  expiredAt?: string | null;
  expiryReason?: string | null;
  sourceThreadId?: string | null;
  sourceSender?: string | null;
  sourceSubject?: string | null;
}

// Auth API
export const authApi = {
  /** Never signs in: the answer is the same whether or not the email already exists. */
  register: async (email: string, password: string, name?: string) => {
    const { data } = await apiClient.post<{ status: string; verificationRequired: boolean }>('/api/auth/register', {
      email,
      password,
      name,
    });
    return data;
  },

  verifyEmail: async (token: string) => {
    await apiClient.post('/api/auth/verify-email', { token });
  },

  resendVerification: async (email: string) => {
    await apiClient.post('/api/auth/resend-verification', { email });
  },

  login: async (email: string, password: string) => {
    const { data } = await apiClient.post<{ user: User; token: string }>('/api/auth/login', {
      email,
      password,
    });
    return data;
  },

  /** Sign this device out (revokes its session server-side). */
  logout: async () => {
    await apiClient.post('/api/auth/logout');
  },

  /** Sign out on every device: all web and extension sessions. */
  logoutAll: async () => {
    await apiClient.post('/api/auth/logout-all');
  },

  /** Permanently delete the account and all data. Password accounts send `password`; Google-only send `confirm`. */
  deleteAccount: async (body: { password?: string; confirm?: string }) => {
    await apiClient.delete('/api/auth/me', { data: body });
  },

  /** All the user's data as JSON (profile, commitments, tasks, contacts, contexts, drafts). */
  exportData: async () => {
    const { data } = await apiClient.get<Blob>('/api/auth/me/export', { responseType: 'blob' });
    return data;
  },

  /** Revoke Togi's Google access and stop scans; keeps the account and its data. */
  disconnectGoogle: async () => {
    await apiClient.post('/api/integrations/google/disconnect');
  },

  getMe: async () => {
    const { data } = await apiClient.get<User>('/api/auth/me');
    return data;
  },

  /** Update editable per-user settings; only the fields sent change. */
  updateMe: async (updates: { waitingOnDefaultDueDays?: number | null; dailyCapacityHours?: number | null }) => {
    const { data } = await apiClient.patch<User>('/api/auth/me', updates);
    return data;
  },

  getGoogleAuthUrl: async () => {
    // withCredentials: the response sets the OAuth nonce cookie (login-CSRF binding); needed
    // when the API is on another origin (local dev). Prod is same-origin.
    const { data } = await apiClient.get<{ url: string }>('/api/auth/google', { withCredentials: true });
    return data;
  },
};

/** One entry in the user's ordered agenda (accepted root tasks with a position). */
export interface AgendaItem {
  id: string;
  title: string;
  agendaOrder: number;
  dealName?: string | null;
}

// Tasks API
export const tasksApi = {
  getAll: async () => {
    const { data } = await apiClient.get<BackendTask[]>('/api/tasks/');
    return data;
  },

  getById: async (id: string) => {
    const { data } = await apiClient.get<BackendTask>(`/api/tasks/${id}`);
    return data;
  },

  /** UI v4: give a hand-added task a backing commitment (idempotent) and set its
   *  holder (pending) / owed-to (yours) / project in one call. */
  ensureCommitment: async (id: string, body: { holder?: PersonInput; owedTo?: PersonInput; primaryContextId?: string }) => {
    const { data } = await apiClient.post<{ taskId: string; commitmentId: string; created: boolean }>(`/api/tasks/${id}/ensure-commitment`, body);
    return data;
  },

  create: async (task: Partial<BackendTask>) => {
    const { data } = await apiClient.post<BackendTask>('/api/tasks/', task);
    return data;
  },

  update: async (id: string, updates: Partial<BackendTask>) => {
    const { data } = await apiClient.patch<BackendTask>(`/api/tasks/${id}`, updates);
    return data;
  },

  complete: async (id: string) => {
    const { data } = await apiClient.post<BackendTask>(`/api/tasks/${id}/complete`);
    return data;
  },

  reorder: async (taskIds: string[], status?: string, parentId?: string) => {
    const { data } = await apiClient.post('/api/tasks/reorder', { taskIds, status, parentId });
    return data;
  },

  /** Renumber the whole agenda (agendaOrder = index+1). Used by dashboard drag
   *  and when dropping/queuing a task into the agenda. */
  reorderAgenda: async (orderedTaskIds: string[]) => {
    const { data } = await apiClient.post('/api/tasks/reorder-agenda', { orderedTaskIds });
    return data;
  },

  /** Insert/move one task to 1-based agenda position K (shifts others >= K). */
  setAgendaPosition: async (id: string, position: number) => {
    const { data } = await apiClient.post<BackendTask>(`/api/tasks/${id}/agenda-position`, { position });
    return data;
  },

  /** The user's ordered agenda (accepted root tasks with a position), asc — feeds the reorder wheel. */
  getAgenda: async (): Promise<AgendaItem[]> => {
    const { data } = await apiClient.get<AgendaItem[]>('/api/tasks/agenda');
    return data;
  },

  delete: async (id: string) => {
    const { data } = await apiClient.delete(`/api/tasks/${id}`);
    return data;
  },

  createSubtask: async (taskId: string, title: string) => {
    const { data } = await apiClient.post<BackendSubTask>(`/api/tasks/${taskId}/subtasks`, { title });
    return data;
  },

  updateSubtask: async (id: string, updates: { title?: string; completed?: boolean }) => {
    const { data } = await apiClient.patch<BackendSubTask>(`/api/tasks/subtasks/${id}`, updates);
    return data;
  },

  nestTask: async (id: string, body: { parentId: string | null; childPosition: number }) => {
    const { data } = await apiClient.patch<BackendTask>(`/api/tasks/${id}/nest`, body);
    return data;
  },

  importBulk: async (rows: BulkImportRow[], sourcePlatform?: string) => {
    const { data } = await apiClient.post<BulkImportResponse>('/api/tasks/import', {
      rows,
      sourcePlatform,
    });
    return data;
  },

  getAwaitingDetail: async (taskId: string) => {
    const { data } = await apiClient.get<AwaitingDetailResponse>(
      `/api/tasks/${taskId}/awaiting-detail`
    );
    return data;
  },
};

/** Composite payload for the awaiting (paused) task detail sidebar. */
interface AwaitingDetailResponse {
  taskId: string;
  history: { date: string; text: string; actor?: 'you' | 'them' | null }[];
  followUps: { date: string; status: 'sent' | 'drafted'; subject?: string | null; body?: string | null }[];
  escalations: unknown[];
  followUpsSent: number;
  followUpDraftReady: boolean;
  followUpSnoozedUntil?: string | null;
}

export interface BulkImportRow {
  title: string;
  description?: string | null;
  priority?: number | null;
  status?: 'not_categorized' | 'needs_attention' | 'pending' | 'scheduled' | 'completed';
  dueDate?: string | null;
  notes?: string | null;
  sourceRef?: string | null;
}

interface BulkImportResponse {
  imported: number;
  skipped: number;
  errors: { row: number; error: string }[];
  taskIds: string[];
}

// Suggestions API (legacy — will be removed in Phase 2 cutover)
export const suggestionsApi = {
  getAll: async () => {
    const { data } = await apiClient.get<BackendAISuggestion[]>('/api/suggestions');
    return data;
  },

  accept: async (
    id: string,
    acceptData?: {
      title?: string;
      description?: string;
      priority?: string;
      status?: string;
      estimatedMinutes?: number;
      dueDate?: string;
    }
  ) => {
    const { data } = await apiClient.post<{ task: BackendTask; suggestion: BackendAISuggestion }>(
      `/api/suggestions/${id}/accept`,
      acceptData || {}
    );
    return data;
  },

  dismiss: async (
    id: string,
    payload?: { reasonCategory?: string; reasonText?: string }
  ) => {
    const body = payload && (payload.reasonCategory || payload.reasonText) ? payload : undefined;
    const { data } = await apiClient.post(`/api/suggestions/${id}/dismiss`, body);
    return data;
  },
};

// === New Commitment pipeline ===

export interface BackendCommitment {
  id: string;
  // Identity / classification
  title: string;
  description: string;
  type:
    | 'standard'
    | 'response'
    | 'received'
    | 'dependency'
    | 'closure_event'
    | 'conditional'
    | 'constraint'
    | 'meeting_prep'
    | 'follow_up_pending';
  direction: 'made' | 'received';
  explicitOrImplicit?: 'explicit' | 'implicit' | null;
  flags: string[];
  confidence?: {
    action?: 'high' | 'medium' | 'low';
    actor?: 'high' | 'medium' | 'low';
    temporal?: 'high' | 'medium' | 'low';
    composite?: 'high' | 'medium' | 'low';
  } | null;
  // Source
  sourceType?: 'email' | 'meeting' | null;
  sourceId?: string | null;
  sourceRef?: string | null;
  sourceThreadId?: string | null;
  sourceSender?: string | null;
  sourceText?: string | null;   // triggering excerpt (evidence; not shown as the "why")
  detectionReasoning?: string | null;  // generated one-line "why" — the brain-icon text
  // Effort / scheduling
  estimatedMinutes: number;
  suggestedDueDate?: string | null;
  // Priority (constant server-side since scoring removal)
  suggestedPriority: number;
  priorityLevel: 'P0' | 'P1' | 'P2' | 'P3' | 'P4';
  suggestedStatus: 'not_categorized' | 'needs_attention' | 'pending' | 'scheduled' | 'completed';
  priorityExplanation: string;
  isQuickTask: boolean;
  // Lifecycle
  status: 'detected' | 'pending' | 'completed' | 'dismissed' | 'escalated';
  acceptedAt?: string | null;
  dismissedAt?: string | null;
  createdAt: string;
  // Deal context
  dealId?: string | null;
  primaryContextId?: string | null;
  // v2.2 Composition Layer
  outputClass?: 'user_commitment' | 'counterparty_commitment' | 'context_event' | 'deferred_intent' | null;
  compositionOrigin?: 'single_atomic' | 'composed' | 'manual_merge' | null;
  atomicRecord?: Array<Record<string, unknown>> | null;
  counterpartyName?: string | null;
  counterpartyEmailOrDomain?: string | null;
  // Completion Detection (V1) — populated when status == completed
  completedAt?: string | null;
  closureChannel?: 'manual' | 'outbound_match' | 'inbound_implicit' | 'task_cascade' | null;
  closureConfidence?: number | null;
  closureArtifactId?: string | null;
  closureThreadId?: string | null;
  // Project (context) — name + the cached ownership tag
  contextName?: string | null;
  /** Server-side rule (`initiative_label`): Initiative → project label → context, never a person. */
  initiativeId?: string | null;
  initiativeName?: string | null;
  projectLabel?: string | null;
  projectOwner?: string | null;
  userIsOwner?: boolean | null;
  dealName?: string | null;
  taskId?: string | null;
  agendaOrder?: number | null;
  // Rollout 06 (ENABLE_UI_V14) — null while the backend flag is off.
  holder?: PersonRef | null;
  owner?: PersonRef | null;
  /** UI v4: everyone a waiting-on item waits on (primary first); [] on your own rows. */
  holders?: PersonRef[];
  /** UI v4: your commitments — who is waiting on it (you when unset). null on WOO rows. */
  owedTo?: PersonRef | null;
  area?: string | null;
  projectDueDate?: string | null;
  nextFollowUpAt?: string | null;
  closureReason?: string | null;
  subtaskCount?: number | null;
  sourceThreadMessageCount?: number | null;
}

/** Who-strip person (rollout 06): the card's holder (does it) / owner (accountable). */
export interface PersonRef {
  name?: string | null;
  email?: string | null;
  isMe: boolean;
}

export interface PersonInput { name?: string | null; email?: string | null }

export interface BackendContext {
  id: string;
  type: string;
  name: string;
  dueDate?: string | null;
}

interface OrgMember { name: string; email: string; title?: string | null }

/** Treat 404 as a normal response (feature off / nothing uploaded) so the global
 *  interceptor doesn't toast "Resource not found." on every panel open. */
const OK_OR_404 = { validateStatus: (s: number) => (s >= 200 && s < 300) || s === 404 };

export interface CompleteCommitmentPayload {
  channel?: 'manual' | 'outbound_match' | 'inbound_implicit';
  confidence?: number;
  artifactId?: string;
  coverage?: 'full' | 'partial' | 'none';
  closureReason?: string;
}

interface CompleteCommitmentResponse {
  commitment: BackendCommitment;
  undoUntil: string | null;
}

export interface AcceptCommitmentPayload {
  title?: string;
  description?: string;
  priority?: number;
  status?: 'not_categorized' | 'needs_attention' | 'pending' | 'scheduled' | 'completed';
  estimatedMinutes?: number;
  dueDate?: string;
  notes?: string;
}

export interface DismissCommitmentPayload {
  reasonCategory?: string;
  reasonText?: string;
}

/** A pending Ch2/Ch3 completion-confirm prompt (medium-confidence classifier hit that
 *  needs the user to confirm). The dashboard attaches each to its task card by commitmentId. */
export interface CompletionPrompt {
  eventId: string;
  commitmentId: string;
  commitmentTitle: string;
  commitmentDescription: string;
  channel: 'outbound_match' | 'inbound_implicit';
  confidence: number;
  coverage: 'full' | 'partial' | 'none' | null;
  reasoning: string | null;
  artifactId: string | null;
  threadId: string | null;
  createdAt: string;
  firstViewedAt: string | null;
  // Provenance — "where this came from" so a confirm-prompt is verifiable, not alien.
  commitmentSourceThreadId?: string | null;
  commitmentSourceSubject?: string | null;
  commitmentCreatedAt?: string | null;
  isParentAccepted?: boolean;
  // Third-party completion: someone else in the thread delivered; confirm records the reason.
  senderRole?: 'counterparty' | 'third_party' | null;
  completedBy?: string | null;
  closureReason?: string | null;
}

export const commitmentsApi = {
  /** Every open commitment across output classes in the card shape (taskId · project label /
   *  context name · holder · counterparty) — the v4 Waiting-on-others index for grouping asks
   *  by initiative. [] on 404 (older backend) so the page degrades to ungrouped, no toast. */
  getOpenIndex: async () => {
    const res = await apiClient.get<BackendCommitment[]>('/api/commitments/display-index', OK_OR_404);
    return res.status === 404 ? [] : res.data;
  },

  getAll: async (statusFilter: string = 'detected') => {
    // Trailing slash matters — backend route is `/`, FastAPI 307s the unslashed form.
    const { data } = await apiClient.get<BackendCommitment[]>(
      `/api/commitments/?status=${encodeURIComponent(statusFilter)}`
    );
    return data;
  },

  accept: async (id: string, payload?: AcceptCommitmentPayload) => {
    const { data } = await apiClient.post<{
      task: BackendTask;
      commitment: BackendCommitment;
    }>(`/api/commitments/${id}/accept`, payload ?? {});
    return data;
  },

  dismiss: async (id: string, payload?: DismissCommitmentPayload) => {
    const body = payload && (payload.reasonCategory || payload.reasonText) ? payload : undefined;
    const { data } = await apiClient.post(`/api/commitments/${id}/dismiss`, body);
    return data;
  },

  snooze: async (id: string, until?: string) => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/${id}/snooze`,
      until ? { until } : {}
    );
    return data;
  },

  /** Mute the follow-up nudge on a waiting-on until `until` (keeps it visible). */
  snoozeFollowup: async (id: string, until: string, mode?: 'date' | 'until_reply') => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/${id}/snooze-followup`,
      { until, ...(mode ? { mode } : {}) }
    );
    return data;
  },

  unsnoozeFollowup: async (id: string) => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/${id}/unsnooze-followup`
    );
    return data;
  },

  update: async (
    id: string,
    payload: { title?: string; description?: string | null; primaryContextId?: string | null; area?: string | null },
  ) => {
    const { data } = await apiClient.patch<BackendCommitment>(`/api/commitments/${id}`, payload);
    return data;
  },

  /** Rollout 06: enriched display row for the dashboard panel. null when the backend
   *  flag is off (404) — callers fall back to Task-only fields. */
  getDisplay: async (id: string) => {
    const res = await apiClient.get<BackendCommitment>(`/api/commitments/${id}/display`, OK_OR_404);
    return res.status === 404 ? null : res.data;
  },

  /** Rollout 06: hand off / back to me / owner change — one row flips in place. */
  setPeople: async (id: string, body: { holder?: PersonInput; owner?: PersonInput; owedTo?: PersonInput; holders?: PersonInput[] }) => {
    const { data } = await apiClient.patch<{ commitment: BackendCommitment; task: BackendTask | null; hidden: boolean }>(
      `/api/commitments/${id}/people`,
      body,
    );
    return data;
  },

  // v2.2 Composition Layer
  split: async (id: string) => {
    const { data } = await apiClient.post<BackendCommitment[]>(
      `/api/commitments/${id}/split`,
    );
    return data;
  },

  merge: async (commitmentIds: string[]) => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/merge`,
      { commitment_ids: commitmentIds },
    );
    return data;
  },

  // Waiting-on (counterparty) merge — keep-primary: promotes the earliest task-backed
  // source into one row, dismisses + removes the rest. Takes commitment ids.
  mergeWaitingOn: async (commitmentIds: string[]) => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/merge-waiting-on`,
      { commitment_ids: commitmentIds },
    );
    return data;
  },

  // Toggle a composed WOO sub-action's done flag / edit its label (check-off only —
  // does not change the parent commitment). Returns the updated atomicRecord list.
  updateSubAction: async (
    commitmentId: string,
    index: number,
    patch: { done?: boolean; title?: string },
  ) => {
    const { data } = await apiClient.patch<Array<Record<string, unknown>>>(
      `/api/commitments/${commitmentId}/sub-actions/${index}`,
      patch,
    );
    return data;
  },

  // Completion Detection (V1)
  complete: async (id: string, payload?: CompleteCommitmentPayload) => {
    const { data } = await apiClient.post<CompleteCommitmentResponse>(
      `/api/commitments/${id}/complete`,
      payload ?? {},
    );
    return data;
  },

  reopen: async (id: string) => {
    const { data } = await apiClient.post<BackendCommitment>(
      `/api/commitments/${id}/reopen`,
    );
    return data;
  },

  /** Reject a completion-confirm prompt ("No, not done") — suppresses re-firing on
   *  re-scan of the same email. Body optional; backend falls back to the latest prompt. */
  dismissCompletionPrompt: async (id: string, payload?: DismissCommitmentPayload) => {
    const body = payload && (payload.reasonCategory || payload.reasonText) ? payload : undefined;
    const { data } = await apiClient.post(`/api/commitments/${id}/completion-prompt/dismiss`, body);
    return data;
  },

  /** Idempotent "seen" beacon for a completion-confirm prompt. */
  viewCompletionPrompt: async (id: string) => {
    await apiClient.post(`/api/commitments/${id}/completion-prompt/view`);
  },
};

// Drafts API

export interface BackendDraft {
  id: string;
  userId: string;
  title: string;
  addedAt: string;
  filledFields: {
    deal?: { label: string; value: string };
    deadline?: string;
    context?: string;
  } | null;
  missingFields: ('deal' | 'deadline' | 'context')[] | null;
  isCustomerFacing: boolean;
  hasTemporalLanguage: boolean;
  hasExternalParty: boolean;
  snoozedUntil: string | null;
  dismissedAt: string | null;
  graduatedTaskId: string | null;
  createdAt: string;
  updatedAt: string;
}

interface CreateDraftPayload {
  title: string;
  filledFields?: BackendDraft['filledFields'];
  missingFields?: BackendDraft['missingFields'];
  isCustomerFacing?: boolean;
  hasTemporalLanguage?: boolean;
  hasExternalParty?: boolean;
}

export interface GraduateDraftPayload {
  score: number;
  fieldValues?: Record<string, string>;
}

export const draftsApi = {
  getAll: async () => {
    const { data } = await apiClient.get<BackendDraft[]>('/api/drafts/');
    return data;
  },

  create: async (payload: CreateDraftPayload) => {
    const { data } = await apiClient.post<BackendDraft>('/api/drafts/', payload);
    return data;
  },

  graduate: async (id: string, payload: GraduateDraftPayload) => {
    const { data } = await apiClient.post<{ task: BackendTask; draft: BackendDraft }>(
      `/api/drafts/${id}/graduate`,
      payload
    );
    return data;
  },

  dismiss: async (id: string) => {
    const { data } = await apiClient.post<BackendDraft>(`/api/drafts/${id}/dismiss`);
    return data;
  },

  snooze: async (id: string, until?: string) => {
    const { data } = await apiClient.post<BackendDraft>(
      `/api/drafts/${id}/snooze`,
      until ? { until } : {}
    );
    return data;
  },
};

// Feedback API

export const contextsApi = {
  /** UI v4 composer "Create … as a new initiative". */
  create: async (name: string) => {
    const { data } = await apiClient.post<BackendContext>('/api/contexts/', { name, type: 'project' });
    return data;
  },
  getAll: async () => {
    const { data } = await apiClient.get<BackendContext[]>('/api/contexts/');
    return data;
  },
  update: async (id: string, payload: { dueDate?: string | null }) => {
    const { data } = await apiClient.patch<BackendContext>(`/api/contexts/${id}`, payload);
    return data;
  },
};

export const orgchartApi = {
  /** Team directory for the people select. 404 (no chart uploaded) → []. */
  getMembers: async () => {
    const res = await apiClient.get<{ members: OrgMember[] }>('/api/orgchart', OK_OR_404);
    return res.status === 404 ? [] : res.data.members;
  },
};

export const feedbackApi = {
  /** Team allowlist check (FEEDBACK_TEAM_USER_IDS): gates the dashboard nav + page. */
  getAccess: async () => {
    const { data } = await apiClient.get<{ isTeam: boolean }>('/api/feedback/access');
    return data;
  },

  /** Registered users on the team allowlist (assignee picker). Team-only. */
  listTeam: async () => {
    const { data } = await apiClient.get<FeedbackTeamMember[]>('/api/feedback/team');
    return data;
  },

  /** Rollout 06: one generic edit-feedback write for a change made on the panel
   *  (placement today). Best-effort — 404 while the backend flag is off. */
  fieldChange: async (body: { commitmentId: string; field: string; before?: unknown; after?: unknown }) => {
    await apiClient.post('/api/feedback/field-change', body, OK_OR_404);
  },

  /** "Togi should have known this": flags the latest edit on the commitment as a ticket. */
  flagEdit: async (commitmentId: string) => {
    await apiClient.post('/api/feedback/flag-edit', { commitmentId });
  },

  listDashboard: async (filters: FeedbackDashboardFilters) => {
    const params: Record<string, string | number | undefined> = {
      userId: filters.userId,
      feedbackType: filters.feedbackType,
      failureStage: filters.failureStage,
      reasonCategory: filters.reasonCategory,
      devStatus: filters.devStatus,
      sla: filters.sla,
      flow: filters.flow,
      area: filters.area,
      ticketType: filters.ticketType,
      priority: filters.priority,
      assigneeId: filters.assigneeId,
      q: filters.q,
      review: filters.review,
      since: filters.since,
      until: filters.until,
      limit: filters.limit ?? 50,
      offset: filters.offset ?? 0,
    };
    // Strip undefined so axios doesn't serialize them
    Object.keys(params).forEach((k) => params[k] === undefined && delete params[k]);
    const { data } = await apiClient.get<FeedbackDashboardPage>('/api/feedback/dashboard', { params });
    return data;
  },

  /** Explicit open of one row: full emails and bodies. The backend logs each call (access_log). */
  getDashboardRow: async (feedbackId: string) => {
    const { data } = await apiClient.get<FeedbackDashboardRow>(`/api/feedback/dashboard/${feedbackId}`);
    return data;
  },

  getStats: async (since?: string, until?: string) => {
    const params: Record<string, string | undefined> = { since, until };
    Object.keys(params).forEach((k) => params[k] === undefined && delete params[k]);
    const { data } = await apiClient.get<FeedbackDashboardStats>('/api/feedback/dashboard/stats', { params });
    return data;
  },

  listUsers: async () => {
    const { data } = await apiClient.get<FeedbackDashboardUser[]>('/api/feedback/dashboard/users');
    return data;
  },

  setStatus: async (feedbackId: string, devStatus: FeedbackDevStatus, devTargetDate?: string | null,
    resolutionNote?: string, extra?: FeedbackStatusExtra) => {
    // devTargetDate omitted = backend keeps the stored one; explicit null clears it.
    // resolutionNote is required by the backend for done / archived.
    const body: Record<string, unknown> = { devStatus, ...extra };
    if (devTargetDate !== undefined) body.devTargetDate = devTargetDate;
    if (resolutionNote !== undefined) body.resolutionNote = resolutionNote;
    const { data } = await apiClient.patch(`/api/feedback/${feedbackId}/status`, body);
    return data;
  },

  /** Ticket fields: only keys present change; null clears. */
  updateTicket: async (feedbackId: string, patch: FeedbackTicketPatch) => {
    await apiClient.patch(`/api/feedback/${feedbackId}`, patch);
  },

  createManual: async (body: CreateManualFeedback) => {
    const { data } = await apiClient.post<FeedbackDashboardRow>('/api/feedback/manual', body);
    return data;
  },

  listCases: async (feedbackId: string) => {
    const { data } = await apiClient.get<FeedbackCase[]>(`/api/feedback/${feedbackId}/cases`);
    return data;
  },

  /** targetTicketId null = split the case out as its own ticket. */
  moveCase: async (feedbackId: string, targetTicketId: string | null) => {
    await apiClient.post(`/api/feedback/${feedbackId}/move-case`, { targetTicketId });
  },

  listComments: async (feedbackId: string) => {
    const { data } = await apiClient.get<FeedbackComment[]>(`/api/feedback/${feedbackId}/comments`);
    return data;
  },

  addComment: async (feedbackId: string, body: string) => {
    const { data } = await apiClient.post<FeedbackComment>(`/api/feedback/${feedbackId}/comments`, { body });
    return data;
  },

  listEvents: async (feedbackId: string) => {
    const { data } = await apiClient.get<FeedbackEvent[]>(`/api/feedback/${feedbackId}/events`);
    return data;
  },

  listAttachments: async (feedbackId: string) => {
    const { data } = await apiClient.get<FeedbackAttachment[]>(`/api/feedback/${feedbackId}/attachments`);
    return data;
  },

  uploadAttachments: async (feedbackId: string, files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append('files', f));
    // The client default is JSON, and axios would then serialise the FormData as JSON.
    // Unset it so the browser sends multipart/form-data with its boundary.
    const { data } = await apiClient.post<FeedbackAttachment[]>(`/api/feedback/${feedbackId}/attachments`, form, {
      headers: { 'Content-Type': undefined },
    });
    return data;
  },

  /** The file needs the Bearer header, so fetch it as a blob and use an object URL. */
  getAttachmentBlob: async (attachmentId: string) => {
    const { data } = await apiClient.get<Blob>(`/api/feedback/attachments/${attachmentId}`, { responseType: 'blob' });
    return data;
  },

  // === Replay (run the same prompt against an alternate Gemini model) ===

  listReplayModels: async () => {
    const { data } = await apiClient.get<{ models: string[] }>('/api/feedback/replay/models');
    return data.models;
  },

  listReplays: async (feedbackId: string, callSite: ReplayCallSite = 'detect_commitments') => {
    const { data } = await apiClient.get<ReplayListResponse>(
      `/api/feedback/${feedbackId}/replays`,
      { params: { call_site: callSite } }
    );
    return data;
  },

  runReplay: async (
    feedbackId: string,
    model: string,
    callSite: ReplayCallSite = 'detect_commitments',
    force = false,
  ) => {
    const { data } = await apiClient.post<ReplayResult>(
      `/api/feedback/${feedbackId}/replay`,
      { model },
      { params: { call_site: callSite, force } }
    );
    return data;
  },

  // === Org-chart validation replay (v2.3) ===
  // Re-runs the captured detect_commitments prompt with the feedback owner's
  // current org chart injected. Used to grade whether a `not_mine` misfire
  // would still happen post-upgrade.
  runOrgchartReplay: async (feedbackId: string) => {
    const { data } = await apiClient.post<OrgchartReplayResult>(
      `/api/feedback/${feedbackId}/replay-orgchart`,
    );
    return data;
  },
};

export type FeedbackType =
  | 'dismiss' | 'edit' | 'false_negative' | 'confirm' | 'reject' | 'reopen' | 'undo'
  | 'manual_ui' | 'manual_backend';
/** Board ticket type (backend feedback_helpers.ticket_type). */
export type FeedbackTicketType = 'dismissed' | 'missed' | 'edited' | 'ui' | 'backend';
export type FailureStage = 'kill_filter' | 'detection' | 'scoring' | 'dedup' | 'unknown';

/** Feedback tracker statuses (docs/specs/feedback-tracker/spec.md). */
export type FeedbackDevStatus = 'new' | 'in_progress' | 'discuss' | 'long_term' | 'verifying' | 'done' | 'archived';
/** Deadline state: New vs its 2-working-day limit, in_progress / discuss / verifying vs the target date. */
export type FeedbackSlaState = 'ok' | 'due_soon' | 'overdue';

export interface FeedbackDashboardFilters {
  userId?: string;
  feedbackType?: FeedbackType;
  failureStage?: FailureStage;
  reasonCategory?: string;
  devStatus?: FeedbackDevStatus;
  sla?: Exclude<FeedbackSlaState, 'ok'>; // open rows past the SLA warn threshold / deadline
  flow?: FeedbackFeature; // feature the ticket came from (backend maps to pipeline)
  area?: FeedbackArea | 'none'; // where the fix lives; 'none' = untagged
  ticketType?: FeedbackTicketType;
  priority?: FeedbackPriority;
  assigneeId?: string; // user id, or 'none'
  q?: string; // FB-<n>, title, body, user's note
  review?: 'due'; // Long Term tickets due for review
  since?: string; // ISO datetime
  until?: string;
  limit?: number;
  offset?: number;
}

export interface FeedbackDashboardEmail {
  id: string;
  emailId: string;
  threadId: string | null;
  subject: string;
  from: string;
}

export interface FeedbackDashboardMeeting {
  id: string;
  meetingId: string;
  meetingName: string;
}

export type FeedbackPriority = 'low' | 'med' | 'high';
/** Feature a ticket came from; `flow` filter. Backend maps each to one pipeline. */
export type FeedbackFeature = 'commitments' | 'completions' | 'waiting_on' | 'closure' | 'manual';
/** Where the fix lives, set at triage (backend feedback_helpers.AREAS). */
export type FeedbackArea = 'ui' | 'backend' | 'detection';
export type FeedbackVerifyStep = 'internal' | 'founders' | 'beta' | 'everyone';

export interface FeedbackDashboardRow {
  /** List views mask emails and drop bodies (SEC-11); getDashboardRow returns the full row. */
  redacted?: boolean;
  id: string;
  ticketNumber: number; // shown as FB-<n>
  userId: string;
  userEmail: string;
  userName: string | null;
  feedbackType: FeedbackType;
  pipeline: string | null;
  reasonCategory: string | null;
  reasonText: string | null;
  editDiff: Record<string, { before: unknown; after: unknown }> | null;
  originalSuggestion: Record<string, unknown> | null;
  commitmentType: string | null;
  flags: string[] | null;
  failureStage: FailureStage | null;
  devStatus: FeedbackDevStatus;
  devStatusAt: string | null;
  devStatusBy: string | null;
  devTargetDate: string | null; // YYYY-MM-DD, when we expect it fixed
  devStartDate: string | null; // first move to in_progress
  completedAt: string | null;
  resolutionNote: string | null; // what was done (done) / why (archived)
  verifyStep: FeedbackVerifyStep | null;
  reviewOn: string | null; // Long Term: when to look at it again (YYYY-MM-DD)
  reviewTrigger: string | null; // Long Term: "bring back when"
  reviewAfterId: string | null; // Long Term: resurfaces when this ticket closes
  dueForReview: boolean;
  title: string;
  body: string | null;
  ticketType: FeedbackTicketType;
  intakeChannel: string | null;
  priority: FeedbackPriority;
  area: FeedbackArea | null;
  assigneeId: string | null;
  assigneeName: string | null;
  userFlagged: boolean | null;
  groupId: string | null; // set on a case: the ticket it joined
  caseCount: number; // tickets: this row + grouped cases
  commentCount: number;
  attachmentCount: number;
  slaDueAt: string | null; // end of the New limit, or of devTargetDate; null when nothing is due
  slaState: FeedbackSlaState | null;
  createdAt: string;
  suggestionId: string | null;
  emailProcessedId: string | null;
  email: FeedbackDashboardEmail | null;
  meetingProcessedId: string | null;
  meeting: FeedbackDashboardMeeting | null;
}

interface FeedbackDashboardPage {
  rows: FeedbackDashboardRow[];
  total: number;
  limit: number;
  offset: number;
}

interface FeedbackDashboardStats {
  total: number;
  byType: Record<string, number>;
  byFailureStage: Record<string, number>;
  byReasonCategory: Record<string, number>;
  byDevStatus: Record<string, number>;
  slaDueSoon: number; // un-windowed
  slaOverdue: number;
  newOverLimit: number; // un-windowed
  dueForReview: number;
  openTickets: number;
  unassignedOpen: number;
  byUser: {
    userId: string;
    userEmail: string;
    userName: string | null;
    count: number;
  }[];
  range: { since: string | null; until: string | null };
}

/** Extra status-PATCH fields: Long Term review + the overdue reason. */
export interface FeedbackStatusExtra {
  reviewOn?: string;
  reviewTrigger?: string | null;
  reviewAfterId?: string | null;
  overdueReason?: string;
}

export interface FeedbackTicketPatch {
  title?: string | null;
  body?: string | null;
  priority?: FeedbackPriority;
  area?: FeedbackArea | null;
  assigneeId?: string | null;
  devTargetDate?: string | null;
  verifyStep?: FeedbackVerifyStep | null;
  ticketType?: 'ui' | 'backend';
  reviewOn?: string | null;
  reviewTrigger?: string | null;
  reviewAfterId?: string | null;
  overdueReason?: string;
}

export interface CreateManualFeedback {
  title: string;
  body?: string;
  ticketType: 'ui' | 'backend';
  priority?: FeedbackPriority;
  assigneeId?: string | null;
  devTargetDate?: string | null;
}

export interface FeedbackCase {
  id: string;
  userEmail: string | null;
  userName: string | null;
  feedbackType: FeedbackType;
  reasonCategory: string | null;
  reasonText: string | null;
  editDiff: Record<string, { before: unknown; after: unknown }> | null;
  commitmentId: string | null;
  emailSubject: string | null;
  meetingName: string | null;
  createdAt: string;
}

export interface FeedbackComment {
  id: string;
  authorId: string | null;
  authorName: string | null;
  body: string;
  createdAt: string;
}

export interface FeedbackEvent {
  id: string;
  actor: string | null;
  kind: string;
  fromValue: string | null;
  toValue: string | null;
  createdAt: string;
}

export interface FeedbackAttachment {
  id: string;
  kind: 'image' | 'video';
  filename: string;
  mimeType: string;
  sizeBytes: number;
  uploadedBy: string | null;
  createdAt: string;
}

export interface FeedbackTeamMember {
  id: string;
  email: string;
  name: string | null;
}

interface FeedbackDashboardUser {
  id: string;
  email: string;
  name: string | null;
  feedbackCount: number;
}

// === Replay (alternate-model A/B from the feedback dashboard) ===

export type ReplayCallSite = 'detect_commitments' | 'score_commitment';

export interface ReplayInvocation {
  id: string;
  callSite: ReplayCallSite | string;
  promptVersion: string;
  modelName: string | null;
  latencyMs: number | null;
  promptTokens: number | null;
  responseTokens: number | null;
  runType: string;
  success: boolean;
  errorMessage: string | null;
  createdAt: string;
}

/** Parsed `commitments` array — mirrors backend DetectedCommitment dataclass. */
export interface ReplayDetectedCommitment {
  type: string;
  direction: string;
  explicit_or_implicit: string;
  description: string;
  source_text: string;
  title: string;
  estimated_minutes: number | null;
  flags: string[];
  confidence: { action?: string; actor?: string; temporal?: string; composite?: string };
}

/** Parsed scoring shape — mirrors backend PriorityScoreResult dataclass. */
export interface ReplayPriorityScore {
  penalty_score: number;
  penalty_justification: string;
  return_score: number;
  return_justification: string;
  composite_score: number;
  time_decay_multiplier: number;
  final_score: number;
  ai_reasoning_line: string;
}

export interface ReplayResult {
  invocation: ReplayInvocation;
  promptText: string;
  responseText: string | null;
  // Shape varies by callSite:
  //   detect_commitments → { commitments: ReplayDetectedCommitment[] }
  //   score_commitment   → ReplayPriorityScore
  parsed: { commitments?: ReplayDetectedCommitment[] } & Partial<ReplayPriorityScore>;
}

interface ReplayListResponse {
  parentInvocationId: string | null;
  callSite: ReplayCallSite | string | null;
  parent: ReplayResult | null;
  replays: ReplayResult[];
}

export interface OrgchartReplayResult {
  before: ReplayResult;
  after: ReplayResult;
  stillEmitsUserCommitment: boolean;
  orgchartMemberCount: number;
}

export interface BackendCalendarEvent {
  id: string;
  title: string;
  start: string; // ISO datetime
  end: string;   // ISO datetime
  location?: string | null;
  meetingUrl?: string | null;
  attendees?: string[];
  type: 'video' | 'in-person' | 'phone';
}

interface BackendEmailAddress {
  name: string;
  email: string;
}

interface BackendEmailMessage {
  id: string;
  from: BackendEmailAddress;
  to: BackendEmailAddress[];
  date: string; // ISO datetime
  subject: string;
  body: string;
  html?: string | null;
  isFromUser: boolean;
}

interface BackendEmailThread {
  id: string;
  subject: string;
  messages: BackendEmailMessage[];
}

// Gmail API
export const gmailApi = {
  getThread: async (threadId: string) => {
    const { data } = await apiClient.get<BackendEmailThread>(
      `/api/gmail/threads/${encodeURIComponent(threadId)}`
    );
    return data;
  },

  /** Every pending Ch2/Ch3 completion-confirm prompt for the user (flat, cross-thread).
   *  The dashboard attaches each to its task card by commitmentId. */
  getCompletionPromptsAll: async () => {
    const { data } = await apiClient.get<CompletionPrompt[]>('/api/gmail/completion-prompts-all');
    return data;
  },
};

// Integrations API
export const integrationsApi = {
  scanGmail: async () => {
    const { data } = await apiClient.post('/api/integrations/gmail/scan');
    return data;
  },

  scanMeetings: async () => {
    const { data } = await apiClient.post('/api/integrations/meetings/scan');
    return data;
  },

  getMeetings: async (weekStart?: string) => {
    const params = weekStart ? { weekStart } : {};
    const { data } = await apiClient.get<BackendCalendarEvent[]>('/api/integrations/meetings', { params });
    return data;
  },
};


// ============================================================================
// Counterparty cadence defaults + follow-up drafts
// ============================================================================

import type {
  CadenceDefaultsResponse,
  CadenceOverride,
  PendingDrafts,
  FollowupDraft,
  FollowupAutoDraft,
} from '@/types/counterparty';


// Follow-up Execution (Spec 5) — draft surfaces + actions.
export const counterpartyFollowupApi = {
  getPendingDrafts: async (params?: { thread_id?: string; context_id?: string }) => {
    const { data } = await apiClient.get<PendingDrafts>(
      '/api/counterparty-followup/pending-drafts', { params },
    );
    return data;
  },

  getDraft: async (draftId: string) => {
    const { data } = await apiClient.get<FollowupDraft>(
      `/api/counterparty-followup/drafts/${draftId}`,
    );
    return data;
  },

  edit: async (draftId: string, body: { subject?: string; body?: string }) => {
    const { data } = await apiClient.post<FollowupDraft>(
      `/api/counterparty-followup/drafts/${draftId}/edit`, body,
    );
    return data;
  },

  compose: async (draftId: string) => {
    const { data } = await apiClient.post<FollowupDraft>(
      `/api/counterparty-followup/drafts/${draftId}/compose`,
    );
    return data;
  },

  /** UI v4 Send: the user's text → native Gmail draft (source thread, else the counterparty's
   *  email). `mode` is the seam for auto-send later; only 'draft' is supported today. */
  composeForCommitment: async (commitmentId: string, body: { body: string; subject?: string; mode?: 'draft' }) => {
    const { data } = await apiClient.post<FollowupDraft & { gmail_url: string }>(
      `/api/counterparty-followup/commitments/${commitmentId}/compose`, { mode: 'draft', ...body },
    );
    return data;
  },

  markSent: async (draftId: string) => {
    const { data } = await apiClient.post<FollowupDraft>(
      `/api/counterparty-followup/drafts/${draftId}/mark-sent`,
    );
    return data;
  },

  reject: async (
    draftId: string,
    body: { reason: string; snooze_hours?: number; timing_or_draft?: string; free_text?: string },
  ) => {
    const { data } = await apiClient.post(
      `/api/counterparty-followup/drafts/${draftId}/reject`, body,
    );
    return data;
  },

  regenerate: async (draftId: string) => {
    const { data } = await apiClient.post<FollowupDraft>(
      `/api/counterparty-followup/drafts/${draftId}/regenerate`,
    );
    return data;
  },

  generateForContext: async (contextId: string) => {
    const { data } = await apiClient.post<FollowupDraft>(
      '/api/counterparty-followup/generate', { context_id: contextId },
    );
    return data;
  },

  staleness: async (commitmentId: string, action: 'confirm' | 'edit' | 'dismiss') => {
    const { data } = await apiClient.post(
      `/api/counterparty-followup/deps/${commitmentId}/staleness/${action}`,
    );
    return data;
  },

  getPreference: async (counterparty: string) => {
    const { data } = await apiClient.get<{ counterparty: string; auto_draft: FollowupAutoDraft }>(
      `/api/counterparty-followup/preferences/${encodeURIComponent(counterparty)}`,
    );
    return data;
  },

  setPreference: async (counterparty: string, autoDraft: FollowupAutoDraft) => {
    const { data } = await apiClient.put(
      `/api/counterparty-followup/preferences/${encodeURIComponent(counterparty)}`,
      { auto_draft: autoDraft },
    );
    return data;
  },
};

export const cadenceApi = {
  list: async () => {
    const { data } = await apiClient.get<CadenceDefaultsResponse>('/api/cadence-defaults');
    return data;
  },

  upsertUserDefaults: async (defaults: Array<{ context_type: string; cadence_days: number }>) => {
    const { data } = await apiClient.put('/api/cadence-defaults/user', defaults);
    return data;
  },

  upsertAccountOverride: async (accountId: string, cadenceDays: number) => {
    const { data } = await apiClient.put<CadenceOverride>(
      `/api/cadence-defaults/account/${accountId}`,
      { cadence_days: cadenceDays },
    );
    return data;
  },

  upsertContextOverride: async (contextId: string, cadenceDays: number) => {
    const { data } = await apiClient.put<CadenceOverride>(
      `/api/cadence-defaults/context/${contextId}`,
      { cadence_days: cadenceDays },
    );
    return data;
  },

  delete: async (id: string) => {
    const { data } = await apiClient.delete(`/api/cadence-defaults/${id}`);
    return data;
  },
};

// Analytics page (UI v4) — GET /api/analytics. Definitions: docs/specs/analytics/spec.md.
// A rate/average is null while it has fewer than `minSample` items; `n` says how many.
export interface AnalyticsRate { value: number | null; n: number }
export interface AnalyticsTrend extends AnalyticsRate { previous: number | null; delta: number | null }
export interface AnalyticsResponse {
  weeks: number;
  timeZone: string;
  minSample: number;
  rangeStart: string;
  doneOnTime: AnalyticsTrend & { onTime: number };
  slippedNow: { value: number; oldestDaysLate: number | null };
  waitingOnOthers: AnalyticsTrend;
  weekly: { weekStart: string; label: string; onTime: number; late: number }[];
  domains: { n: number; areas: { name: string; count: number; share: number }[] };
  slowest: { windowDays: number | null; people: { name: string; days: number; n: number; overWindow: boolean }[] };
  nudges: { afterNudge: AnalyticsRate; noNudge: AnalyticsRate };
  load: {
    capacityPerDay: number;
    capacityWeek: number;
    totalHours: number;
    unestimated: number;
    calendarAvailable: boolean;
    days: { date: string; label: string; taskHours: number; meetingHours: number; hours: number; over: boolean }[];
  };
  decisions: { n: number; oldestDue: string | null; items: { id: string; title: string; dueDate: string | null }[] };
}

export const analyticsApi = {
  get: async (weeks: 4 | 8, tz?: string) => {
    const { data } = await apiClient.get<AnalyticsResponse>('/api/analytics', { params: { weeks, tz } });
    return data;
  },
};
