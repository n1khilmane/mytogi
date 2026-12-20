/**
 * Togi API client for Chrome extension.
 *
 * Content scripts run in the page's origin (mail.google.com) and are blocked
 * by CORS when calling the backend. All fetches are proxied through the
 * background service worker, which has host_permissions and no CORS limits.
 *
 * Popup / service worker: use direct fetch (extension origin, no CORS issues).
 */

import { storage } from './storage';
import { RENEWAL_FAILED_BODY, refreshSession, renewalFailedStatus } from './session';
import { threadCache } from './cache';
import { retryAfterMs } from './retry';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

/**
 * Detect whether we're running inside a content script (page origin).
 * Content scripts must proxy requests through the service worker to avoid CORS.
 */
function isContentScript(): boolean {
  try {
    return (
      typeof location !== 'undefined' &&
      location.protocol === 'https:' &&
      !location.href.startsWith('chrome-extension://')
    );
  } catch {
    return false;
  }
}

const ORPHANED_MESSAGE = 'Togi was updated — reload Gmail to continue';

/**
 * Fetch wrapper that routes through the background service worker when in
 * content script context (avoids CORS), or uses direct fetch otherwise.
 * The service-worker path is CORS-exempt only because the API host is in
 * manifest host_permissions — the backend allows no chrome-extension origin.
 */
type FetchOptions = { method?: string; headers?: Record<string, string>; body?: string };
type FetchResult = { ok: boolean; status: number; body: string };

/** One request; on 401 renew the session once (lib/session.ts) and replay with the new token. */
async function extensionFetch(url: string, options: FetchOptions = {}): Promise<FetchResult> {
  const res = await extensionFetchOnce(url, options);
  if (res.status !== 401 || !options.headers?.Authorization) return res;
  // Content scripts are proxied through the worker's fetchWithRetry, which already renewed and
  // replayed (or turned a transient renewal failure into 503): a 401 here is final. A second
  // renewal would only double refresh traffic at every access-token expiry.
  if (isContentScript()) return res;
  // Always through the service worker (api.ts never runs there): its single in-flight renewal
  // is shared by content scripts, popup and sidebar. A popup renewing directly could race the
  // worker, and the server's grace re-issue rotates out whichever token was stored first (#137).
  const fresh = await refreshSession(true);
  if (!fresh) {
    return (await renewalFailedStatus()) === 401 ? res : { ok: false, status: 503, body: RENEWAL_FAILED_BODY };
  }
  return extensionFetchOnce(url, { ...options, headers: { ...options.headers, Authorization: `Bearer ${fresh}` } });
}

async function extensionFetchOnce(url: string, options: FetchOptions = {}): Promise<FetchResult> {
  // Any mutation may change what the thread-open GETs return — drop the whole
  // per-thread cache in one place instead of per-handler invalidation calls.
  const method = (options.method ?? 'GET').toUpperCase();
  if (method !== 'GET') threadCache.invalidate();

  if (isContentScript()) {
    // After the extension updates or reloads, the content script already running in
    // an open Gmail tab is orphaned: chrome.runtime.id is gone and every message
    // throws "Extension context invalidated". Say what to do instead of that.
    if (!chrome.runtime?.id) throw new Error(ORPHANED_MESSAGE);
    // Proxy through background service worker (which applies the 429/503
    // retry policy — see fetchWithRetry in service-worker.ts)
    return new Promise((resolve, reject) => {
      try {
        chrome.runtime.sendMessage(
          { type: 'FETCH', url, method: options.method, headers: options.headers, body: options.body },
          (response) => {
            if (chrome.runtime.lastError) {
              reject(new Error(chrome.runtime.lastError.message));
              return;
            }
            resolve(response);
          }
        );
      } catch (err) {
        reject(new Error(chrome.runtime?.id ? String(err) : ORPHANED_MESSAGE));
      }
    });
  }

  // Direct fetch for popup or service worker — same transient-error policy as
  // the proxy: one retry on 429/503 honoring Retry-After (capped at 10 s).
  const doFetch = () =>
    fetch(url, { method: options.method ?? 'GET', headers: options.headers, body: options.body });
  let res = await doFetch();
  if (res.status === 429 || res.status === 503) {
    const delayMs = retryAfterMs(res.headers.get('Retry-After')) ?? 1000;
    await new Promise((resolve) => setTimeout(resolve, delayMs));
    res = await doFetch();
  }
  const body = await res.text();
  return { ok: res.ok, status: res.status, body };
}

async function getAuthHeaders(): Promise<Record<string, string>> {
  const token = await storage.getToken();
  return {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };
}

async function getBaseUrl(): Promise<string> {
  return storage.getApiUrl();
}

// ── Public API functions ──────────────────────────────────────────────────────

export interface AcceptOverrides {
  title?: string;
  description?: string;
  /** Maps to backend AcceptSuggestionRequest.priority (0-100) */
  priority?: number;
  /** Always send needs_attention so task appears in the active list */
  status?: string;
  estimatedMinutes?: number | null;
  /** ISO date string YYYY-MM-DD — backend coerces to datetime */
  dueDate?: string | null;
  /** ISO date string YYYY-MM-DD — in-app reminder (no email dispatch) */
  reminderDate?: string | null;
  notes?: string;
  /** Accept INTO the agenda at this 1-based position (reorder wheel). Shifts
   *  existing tasks down. Omitted → unordered (dashboard "to order" queue). */
  agendaOrder?: number;
}

export interface AgendaItem {
  id: string;
  title: string;
  agendaOrder: number;
  dealName?: string | null;
}

/** The user's ordered agenda (accepted tasks with a position), asc — feeds the reorder wheel. */
export async function fetchAgenda(): Promise<AgendaItem[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/tasks/agenda`, { headers });
  if (!res.ok) throw new ApiError(res.status, `Failed to load agenda: ${res.status}`);
  try {
    return JSON.parse(res.body) as AgendaItem[];
  } catch {
    return [];
  }
}

/** Insert/move one task to 1-based agenda position K (shifts others >= K). Used to
 *  place a just-added manual task via the reorder wheel. */
export async function setAgendaPosition(id: string, position: number): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/tasks/${id}/agenda-position`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ position }),
  });
  if (!res.ok) throw new ApiError(res.status, `Failed to set agenda position: ${res.status}`);
}

/** Current user's editable settings (default-due for waiting-ons). Best-effort; returns
 *  a safe default (unset → 7) on failure so the add dialog still pre-fills sensibly. */
export async function fetchUserSettings(): Promise<{ waitingOnDefaultDueDays: number | null }> {
  try {
    const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
    const res = await extensionFetch(`${baseUrl}/api/auth/me`, { headers });
    if (!res.ok) return { waitingOnDefaultDueDays: null };
    const data = JSON.parse(res.body) as { waitingOnDefaultDueDays?: number | null };
    return { waitingOnDefaultDueDays: data.waitingOnDefaultDueDays ?? null };
  } catch {
    return { waitingOnDefaultDueDays: null };
  }
}

export interface DismissPayload {
  reasonCategory?: string;
  reasonText?: string;
  /** WOO dismiss only: the user's corrected project / project owner. Lands on the
   *  feedback ticket as before→after AND overrides the detection ownership cache. */
  correctedProject?: string;
  correctedOwner?: string;
}

// ── New Commitment pipeline ──────────────────────────────────────────────────

export interface BackendCommitment {
  id: string;
  title: string;
  description: string;
  type: string;
  direction: 'made' | 'received';
  explicitOrImplicit?: 'explicit' | 'implicit' | null;
  flags: string[];
  confidence?: Record<string, unknown> | null;
  sourceType?: 'email' | 'meeting' | null;
  sourceId?: string | null;
  sourceRef?: string | null;
  sourceThreadId?: string | null;
  sourceSender?: string | null;
  sourceText?: string | null;   // triggering excerpt (evidence; not shown as the "why")
  detectionReasoning?: string | null;  // generated one-line "why" — the brain-icon text on every card
  estimatedMinutes: number;
  suggestedDueDate?: string | null;
  reminderDate?: string | null;
  notes?: string | null;
  link?: string | null;
  suggestedPriority: number;
  priorityLevel: 'P0' | 'P1' | 'P2' | 'P3' | 'P4';
  suggestedStatus: 'not_categorized' | 'needs_attention' | 'pending' | 'scheduled' | 'completed';
  priorityExplanation: string;
  isQuickTask: boolean;
  status: 'detected' | 'pending' | 'completed' | 'dismissed' | 'escalated';
  acceptedAt?: string | null;
  dismissedAt?: string | null;
  createdAt: string;
  dealId?: string | null;
  primaryContextId?: string | null;
  // Project ownership (card ⓘ) — context name + cached Gate C tag. All null = not assessed.
  contextName?: string | null;
  /** Backend label: Initiative → project label → context, never a person (null = none). */
  initiativeName?: string | null;
  projectLabel?: string | null;
  projectOwner?: string | null;
  userIsOwner?: boolean | null;
  ownershipReasoning?: string | null;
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
  // Deal context (joined from DealContext by dealId) — for the card anchor line
  dealName?: string | null;
  dealValue?: number | null;
  dealStage?: string | null;
  // Linked Task id (set once accepted) — deep-link target for the web dashboard
  taskId?: string | null;
  // Linked task's manual agenda rank (card #); null/undefined → "N/A"
  agendaOrder?: number | null;
  // ── Rollout 06 (server ENABLE_UI_V14) — absent/null while the flag is off ──
  holder?: PersonRef | null;
  owner?: PersonRef | null;
  area?: string | null;
  projectDueDate?: string | null;
  nextFollowUpAt?: string | null;
  closureReason?: string | null;
  subtaskCount?: number | null;
  subtasks?: SubtaskRef[] | null;
  /** Processed messages in the source thread (approximate). */
  sourceThreadMessageCount?: number | null;
}

/** Who-strip person (rollout 06): the card's holder / owner. */
export interface PersonRef { name?: string | null; email?: string | null; isMe: boolean }
export interface SubtaskRef { id: string; title: string; completed: boolean }
export interface PeopleBody {
  holder?: { name?: string | null; email?: string | null };
  owner?: { name?: string | null; email?: string | null };
}
export interface ProjectRef { id: string; name: string; type?: string | null; dueDate?: string | null }

export async function fetchCommitments(
  messageId: string,
  threadId?: string | null,
  includeCounterparty = false
): Promise<BackendCommitment[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams({ messageId });
  if (threadId) params.set('threadId', threadId);
  if (includeCounterparty) params.set('includeCounterparty', 'true');
  const url = `${baseUrl}/api/gmail/contextual-commitments?${params.toString()}`;

  const res = await extensionFetch(url, { headers });

  if (res.status === 401) {
    throw new ApiError(401, 'Token expired. Please reconnect from the extension popup.');
  }
  if (res.status === 410) {
    throw new ApiError(410, 'Togi has been updated. Please reload Gmail to get the latest extension version.');
  }
  if (!res.ok) {
    throw new ApiError(res.status, `Backend error ${res.status}`);
  }

  const data = JSON.parse(res.body);
  if (Array.isArray(data)) return data;
  if (data?.commitments && Array.isArray(data.commitments)) return data.commitments;
  return [];
}

export async function acceptCommitment(
  id: string,
  overrides?: AcceptOverrides
): Promise<{ taskId: string | null }> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const body = { status: 'needs_attention', ...overrides };
  if (body.dueDate && body.dueDate.length === 10) {
    body.dueDate = `${body.dueDate}T00:00:00`;
  }
  if (body.reminderDate && body.reminderDate.length === 10) {
    body.reminderDate = `${body.reminderDate}T00:00:00`;
  }
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/accept`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    console.error('[togi] commitment accept failed', res.status, res.body);
    throw new ApiError(res.status, `Failed to accept: ${res.status}`);
  }
  // Response is AcceptCommitmentResponse { task, commitment }. Surface the new
  // Task id so the caller can deep-link to it.
  try {
    const data = JSON.parse(res.body);
    return { taskId: data?.task?.id ?? null };
  } catch {
    return { taskId: null };
  }
}

/** PATCH a commitment's editable fields (title/description). Used by the closure
 *  card's edit affordance; the backend records an edit-feedback row (closure_v1). */
export async function editCommitment(
  id: string,
  fields: {
    title?: string; description?: string; notes?: string; link?: string;
    dueDate?: string | null; reminderDate?: string | null;
    estimatedMinutes?: number | null;
    primaryContextId?: string | null; area?: string | null;
  },
): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const body: Record<string, unknown> = { ...fields };
  // Date inputs are YYYY-MM-DD; backend wants a datetime — append midnight.
  for (const k of ['dueDate', 'reminderDate'] as const) {
    const v = body[k];
    if (typeof v === 'string' && v.length === 10) body[k] = `${v}T00:00:00`;
  }
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}`, {
    method: 'PATCH',
    headers,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    console.error('[togi] commitment edit failed', res.status, res.body);
    throw new ApiError(res.status, `Failed to edit: ${res.status}`);
  }
}

export async function dismissCommitment(id: string, payload?: DismissPayload): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const hasPayload = payload && (
    payload.reasonCategory || payload.reasonText || payload.correctedProject || payload.correctedOwner
  );
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/dismiss`, {
    method: 'POST',
    headers,
    body: hasPayload ? JSON.stringify(payload) : undefined,
  });
  if (!res.ok) throw new ApiError(res.status, `Failed to dismiss: ${res.status}`);
}

// ── Completion Detection (V1) ─────────────────────────────────────────────────

interface CompletePayload {
  /** ClosureChannel value. Defaults server-side to 'manual' when omitted. */
  channel?: 'manual' | 'outbound_match' | 'inbound_implicit';
  /** Classifier confidence (0-1). Only set when accepting a Ch2/Ch3 confirm prompt. */
  confidence?: number;
  /** Gmail messageId that triggered detection. Only set for Ch2/Ch3. */
  artifactId?: string;
  /** Coverage assessment from Ch2 classifier (full|partial|none). */
  coverage?: 'full' | 'partial' | 'none';
  /** "Already done — Togi missed this": user picked the email that completed it.
   *  Backend files a completion_v1 false_negative dev ticket. Plain Done never sets it. */
  reportMissed?: boolean;
}

interface CompletionResponse {
  commitment: BackendCommitment;
  /** ISO timestamp after which /reopen will refuse. Drives the Undo affordance. */
  undoUntil: string | null;
}

export async function completeCommitment(
  id: string,
  payload?: CompletePayload,
): Promise<CompletionResponse> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/complete`, {
    method: 'POST',
    headers,
    body: payload ? JSON.stringify(payload) : undefined,
  });
  if (!res.ok) {
    console.error('[togi] commitment complete failed', res.status, res.body);
    throw new ApiError(res.status, `Failed to complete: ${res.status}`);
  }
  return JSON.parse(res.body) as CompletionResponse;
}

export async function reopenCommitment(
  id: string,
  payload?: DismissPayload,
): Promise<BackendCommitment> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const hasReason = payload && (payload.reasonCategory || payload.reasonText);
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/reopen`, {
    method: 'POST',
    headers,
    body: hasReason ? JSON.stringify(payload) : undefined,
  });
  if (!res.ok) {
    let detail = `Failed to reopen: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  return JSON.parse(res.body) as BackendCommitment;
}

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
  // Provenance — where the commitment came from, so the prompt is verifiable not alien.
  commitmentSourceThreadId?: string | null;
  commitmentSourceSubject?: string | null;
  commitmentCreatedAt?: string | null;
  isParentAccepted?: boolean;
  // Third-party completion: someone else in the thread delivered (the server records the reason on confirm).
  senderRole?: 'counterparty' | 'third_party' | null;
  completedBy?: string | null;
  closureReason?: string | null;
}

export async function fetchCompletionPrompts(
  messageId: string,
  threadId?: string | null,
): Promise<CompletionPrompt[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams({ messageId });
  if (threadId) params.set('threadId', threadId);
  const res = await extensionFetch(
    `${baseUrl}/api/gmail/completion-prompts?${params.toString()}`,
    { headers },
  );
  if (!res.ok) {
    // Non-fatal — the sidebar can still render commitments without prompts.
    console.warn('[togi] completion-prompts fetch failed', res.status);
    return [];
  }
  try {
    const data = JSON.parse(res.body);
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

/** Mark a confirm prompt as viewed (idempotent — only the first call records). */
export async function viewCompletionPrompt(commitmentId: string): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(
    `${baseUrl}/api/commitments/${commitmentId}/completion-prompt/view`,
    { method: 'POST', headers },
  );
  if (!res.ok) {
    // Soft failure — telemetry only. Don't block the user.
    console.warn('[togi] view prompt failed', res.status);
  }
}

export async function dismissCompletionPrompt(
  commitmentId: string,
  artifactId?: string | null,
  channel?: string | null,
  payload?: DismissPayload,
): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const reason = payload && (payload.reasonCategory || payload.reasonText) ? payload : undefined;
  const body =
    artifactId || channel || reason
      ? JSON.stringify({ artifactId, channel, ...reason })
      : undefined;
  const res = await extensionFetch(
    `${baseUrl}/api/commitments/${commitmentId}/completion-prompt/dismiss`,
    { method: 'POST', headers, body },
  );
  if (!res.ok) {
    throw new ApiError(res.status, `Failed to dismiss prompt: ${res.status}`);
  }
}

// ── Counterparty Commitment Completion Detection (Spec 4) — closure surfaces ──

export interface CounterpartyClosureRecord {
  id: string;
  title: string;
  description: string | null;
  actor_name: string | null;
  actor_email_or_domain: string | null;
  status: string;
  closure_engagement_state: 'pending' | 'confirmed' | 'undone' | 'rejected' | null;
  closure_reason: string | null;
  closure_confidence: number | null;
  fulfilling_evidence: string | null;
  closure_detection_at: string | null;
  completed_at: string | null;
  undo_until: string | null;
  context_id: string | null;
  source_thread_id: string | null;
}

export interface PendingClosuresResponse {
  suggestions: CounterpartyClosureRecord[];
  recently_closed: CounterpartyClosureRecord[];
}

export async function fetchPendingClosures(
  threadId?: string | null,
  contextId?: string | null,
): Promise<PendingClosuresResponse> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams();
  if (threadId) params.set('thread_id', threadId);
  if (contextId) params.set('context_id', contextId);
  const qs = params.toString();
  const res = await extensionFetch(
    `${baseUrl}/api/counterparty-closure/pending${qs ? `?${qs}` : ''}`,
    { headers },
  );
  if (!res.ok) {
    console.warn('[togi] pending-closures fetch failed', res.status);
    return { suggestions: [], recently_closed: [] };
  }
  try {
    return JSON.parse(res.body);
  } catch {
    return { suggestions: [], recently_closed: [] };
  }
}

async function closurePost(path: string, body?: unknown): Promise<Record<string, unknown>> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/counterparty-closure/${path}`, {
    method: 'POST',
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    throw new ApiError(res.status, `Closure action failed: ${res.status}`);
  }
  return res.body ? JSON.parse(res.body) : {};
}

export const confirmClosure = (recordId: string) => closurePost(`${recordId}/confirm`);
export const dismissClosureSuggestion = (recordId: string, payload?: DismissPayload) =>
  closurePost(`${recordId}/dismiss-suggestion`, payload
    ? { reason_category: payload.reasonCategory, reason_text: payload.reasonText }
    : undefined);
export const ackFulfilledClosure = (recordId: string) =>
  closurePost(`${recordId}/ack-fulfilled`);
export const reopenClosure = (
  recordId: string,
  mode: 'undo' | 'reject' = 'undo',
  reason?: string,
  freeText?: string,
) => closurePost(`${recordId}/reopen`, { mode, reason, free_text: freeText });
/** Override a waiting-on's follow-up date (calendar edit on the WOO card). */
export const overrideWaitingOnDate = (recordId: string, newDate: string) =>
  closurePost(`${recordId}/date-override`, { new_date: newDate });
// ── Follow-up Execution (Spec 5) — draft surfaces in the Gmail sidebar ────────

export interface FollowupDraftRecord {
  id: string;
  status: 'generating' | 'ready' | 'awaiting_mark_sent' | 'sent' | 'rejected' | 'superseded';
  tone_level: number;
  subject: string | null;
  body: string | null;
  edited: boolean;
  counterparty: string | null;
  actor_name: string | null;
  context_id: string | null;
  thread_id: string | null;
  dependency_ids: string[];
  lead_summary: string | null;
  gmail_draft_id: string | null;
  mark_sent_deadline: string | null;
  next_follow_up_at: string | null;
  prior_follow_up_count: number | null;
  generated_at: string | null;
  sent_at: string | null;
}

export interface PendingFollowupDraftsResponse {
  drafts: FollowupDraftRecord[];
}

export async function fetchPendingFollowupDrafts(
  threadId?: string | null,
): Promise<PendingFollowupDraftsResponse> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams();
  if (threadId) params.set('thread_id', threadId);
  const qs = params.toString();
  const res = await extensionFetch(
    `${baseUrl}/api/counterparty-followup/pending-drafts${qs ? `?${qs}` : ''}`,
    { headers },
  );
  if (!res.ok) {
    console.warn('[togi] pending-followup-drafts fetch failed', res.status);
    return { drafts: [] };
  }
  try {
    return JSON.parse(res.body);
  } catch {
    return { drafts: [] };
  }
}

async function followupPost(path: string, body?: unknown): Promise<Record<string, unknown>> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/counterparty-followup/${path}`, {
    method: 'POST',
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    throw new ApiError(res.status, `Follow-up action failed: ${res.status}`);
  }
  return res.body ? JSON.parse(res.body) : {};
}

/** On-demand "Draft follow-up" for a WOO card — generates a draft for the record's context
 *  (surfaces as a FollowupDraftCard). Throws 409 if an active draft already exists. */
export const generateFollowupForContext = (contextId: string) =>
  followupPost('generate', { context_id: contextId });
export const editFollowupDraft = (draftId: string, body: { subject?: string; body?: string }) =>
  followupPost(`drafts/${draftId}/edit`, body);
export const composeFollowupDraft = (draftId: string) => followupPost(`drafts/${draftId}/compose`);
export const markFollowupSent = (draftId: string) => followupPost(`drafts/${draftId}/mark-sent`);
export const rejectFollowupDraft = (
  draftId: string,
  reason: string,
  extra?: { snooze_hours?: number; timing_or_draft?: string; free_text?: string },
) => followupPost(`drafts/${draftId}/reject`, { reason, ...(extra || {}) });

// v2.2 Composition Layer — manual Split / Merge actions.

export async function splitCommitment(id: string): Promise<BackendCommitment[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/split`, {
    method: 'POST',
    headers,
  });
  if (!res.ok) throw new ApiError(res.status, `Failed to split: ${res.status}`);
  try {
    return JSON.parse(res.body) as BackendCommitment[];
  } catch {
    return [];
  }
}

export async function mergeCommitments(ids: string[]): Promise<BackendCommitment | null> {
  if (ids.length < 2) throw new ApiError(400, 'Merge requires at least two commitments.');
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/commitments/merge`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ commitment_ids: ids }),
  });
  if (!res.ok) {
    let detail = `Failed to merge: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  try {
    return JSON.parse(res.body) as BackendCommitment;
  } catch {
    return null;
  }
}

export type CreateTaskStatus =
  | 'not_categorized'
  | 'needs_attention'
  | 'pending'
  | 'scheduled';

interface CreateTaskPayload {
  title: string;
  description?: string | null;
  priority?: number; // 0-100, default 50
  status?: CreateTaskStatus; // default 'not_categorized'
  estimatedMinutes?: number | null;
  dueDate?: string | null;
  reminderDate?: string | null;
  source?: string | null;
  sourceRef?: string | null;
  sourceId?: string | null;
  notes?: string | null;
  link?: string | null;
  linkLabel?: string | null;
  category?: string | null; // "area" on the client
  parentId?: string | null; // subtask of this task (rollout 06 card subtasks)
}

export async function createTask(payload: CreateTaskPayload): Promise<{ id: string }> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/tasks/`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
  });
  if (!res.ok) {
    let detail = `Failed to create task: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  try {
    return JSON.parse(res.body) as { id: string };
  } catch {
    return { id: '' };
  }
}

interface CreateCommitmentFromEmailPayload {
  gmailMessageId: string;
  threadId?: string | null;
  title: string;
  description?: string | null;
  priority?: number; // 0-100
  status?: CreateTaskStatus; // target column for the linked Task
  estimatedMinutes?: number | null;
  counterpartyName?: string | null;
  counterpartyEmailOrDomain?: string | null;
  dueDate?: string | null;
  reminderDate?: string | null;
  // Parity with the dashboard "Add task" fields (persisted on commitment + linked Task).
  notes?: string | null;
  link?: string | null;
  linkLabel?: string | null;
  area?: string | null;
}

/**
 * Manually add a commitment from the extension. Unlike createTask (a bare to-do),
 * this creates a thread-linked, counterparty-aware user_commitment that's
 * immediately accepted — so it shows in the sidebar as an accepted commitment and
 * is tracked by completion/counterparty detection, just like a detected one.
 */
export async function createCommitmentFromEmail(
  payload: CreateCommitmentFromEmailPayload
): Promise<{ commitmentId: string | null; taskId: string | null }> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  // Date inputs are YYYY-MM-DD; backend wants a datetime — append midnight (mirrors accept/edit).
  const body: Record<string, unknown> = { ...payload };
  for (const k of ['dueDate', 'reminderDate'] as const) {
    const v = body[k];
    if (typeof v === 'string' && v.length === 10) body[k] = `${v}T00:00:00`;
  }
  const res = await extensionFetch(`${baseUrl}/api/commitments/from-email`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `Failed to add commitment: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  try {
    const data = JSON.parse(res.body) as { commitment?: { id?: string }; task?: { id?: string } };
    return { commitmentId: data.commitment?.id ?? null, taskId: data.task?.id ?? null };
  } catch {
    return { commitmentId: null, taskId: null };
  }
}

export interface ThreadMessageSummary {
  id: string;          // Gmail API hex message ID
  senderName: string;
  senderEmail: string;
  subject: string;
  snippet: string;
  receivedAt: string;  // ISO timestamp
  /** First To: recipient + whether YOU sent it (manual-WOO "who" prefill). */
  toName?: string;
  toEmail?: string;
  isFromUser?: boolean;
}

export async function fetchThreadMessages(threadId: string): Promise<ThreadMessageSummary[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const url = `${baseUrl}/api/gmail/threads/${encodeURIComponent(threadId)}/messages`;
  const res = await extensionFetch(url, { headers });
  if (res.status === 403) {
    throw new ApiError(403, 'Gmail not connected. Reconnect from the extension popup.');
  }
  if (!res.ok) {
    throw new ApiError(res.status, `Failed to list thread messages: ${res.status}`);
  }
  try {
    return JSON.parse(res.body) as ThreadMessageSummary[];
  } catch {
    return [];
  }
}

interface FalseNegativePayload {
  gmailMessageId: string;
  reasonCategory: string;
  reasonText: string;
  /** Which flow the miss belongs to. Omit for user commitments ("commitment_v1");
   *  the WOO "missed one" reporter passes "counterparty_v1". */
  pipeline?: string;
}

export async function reportFalseNegative(payload: FalseNegativePayload): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/feedback/false-negative`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
  });
  if (res.status === 404) {
    throw new ApiError(404, 'This email has not been processed yet — open it so Togi indexes it, then try again.');
  }
  if (!res.ok) throw new ApiError(res.status, `Failed to report: ${res.status}`);
}

/**
 * Re-run the AI detection pipeline for the currently-open Gmail message.
 * Returns the new suggestion list (already enriched with sender/subject/threadId).
 */
interface RedetectStatus {
  status: 'idle' | 'pending' | 'done' | 'failed';
  messageId?: string | null;
  suggestionCount?: number | null;
  error?: string | null;
  updatedAt?: string | null;
}

/**
 * Kick off a background re-detection. Returns 202 immediately — the scan runs
 * asynchronously on the server. Poll getRedetectStatus to learn when it's done.
 */
export async function redetectMessage(messageId: string): Promise<RedetectStatus> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(
    `${baseUrl}/api/gmail/messages/${encodeURIComponent(messageId)}/re-detect`,
    { method: 'POST', headers }
  );
  if (res.status === 401) {
    throw new ApiError(401, 'Token expired. Please reconnect from the extension popup.');
  }
  if (!res.ok) {
    throw new ApiError(res.status, `Re-detection failed: ${res.status}`);
  }
  try {
    return JSON.parse(res.body) as RedetectStatus;
  } catch {
    return { status: 'pending', messageId };
  }
}

/**
 * Poll the current re-detect status for a message. Returns `idle` when no
 * re-detect has been enqueued (or its status key has expired).
 */
export async function getRedetectStatus(messageId: string): Promise<RedetectStatus> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(
    `${baseUrl}/api/gmail/messages/${encodeURIComponent(messageId)}/redetect-status`,
    { method: 'GET', headers }
  );
  if (res.status === 401) {
    throw new ApiError(401, 'Token expired.');
  }
  if (!res.ok) {
    throw new ApiError(res.status, `Status check failed: ${res.status}`);
  }
  try {
    return JSON.parse(res.body) as RedetectStatus;
  } catch {
    return { status: 'idle', messageId };
  }
}

// ── Reply Follow-up (post-reply results tray) ────────────────────────────────

export interface ReplyTrackingEntry {
  threadId: string;
  messageId: string | null;
  since: number; // ms
  // processing = reply not yet scanned; ready = has results; empty = scanned, nothing
  // to confirm; dismissed = user closed it.
  status: 'processing' | 'ready' | 'empty' | 'dismissed';
  processed: boolean;
  confirmPrompts: CompletionPrompt[];
  autoCompleted: BackendCommitment[];
  counterparty: BackendCommitment[];
  lastPolledAt: number;
}

// ── SSE streaming (for chat) ─────────────────────────────────────────────────

export interface SSEStream {
  onEvent: (cb: (event: string, data: string) => void) => void;
  onEnd: (cb: () => void) => void;
  onError: (cb: (error: string) => void) => void;
  abort: () => void;
}

/**
 * Open an SSE stream through the service worker port.
 * Returns an SSEStream object with event callbacks.
 */
function streamFetch(
  url: string,
  options: { method?: string; headers?: Record<string, string>; body?: string }
): SSEStream {
  let eventCb: ((event: string, data: string) => void) | null = null;
  let endCb: (() => void) | null = null;
  let errorCb: ((error: string) => void) | null = null;

  const port = chrome.runtime.connect({ name: 'stream' });

  port.onMessage.addListener((msg) => {
    if (msg.type === 'SSE_EVENT' && eventCb) {
      eventCb(msg.event, msg.data);
    } else if (msg.type === 'STREAM_END') {
      endCb?.();
      port.disconnect();
    } else if (msg.type === 'STREAM_ERROR') {
      errorCb?.(msg.error);
      port.disconnect();
    }
  });

  port.onDisconnect.addListener(() => {
    if (chrome.runtime.lastError) {
      errorCb?.(chrome.runtime.lastError.message ?? 'Port disconnected');
    }
  });

  // Send the request to start streaming
  port.postMessage({
    type: 'FETCH_STREAM',
    url,
    method: options.method ?? 'POST',
    headers: options.headers,
    body: options.body,
  });

  return {
    onEvent(cb) { eventCb = cb; },
    onEnd(cb) { endCb = cb; },
    onError(cb) { errorCb = cb; },
    abort() { port.disconnect(); },
  };
}

// ── Chat API ────────────────────────────────────────────────────────────────

export interface ChatContext {
  active_deal_id?: string;
  active_view: string;
  email_subject?: string;
  gmail_message_id?: string;
}

export function sendChatMessage(
  message: string,
  sessionId: string | null,
  context: ChatContext
): SSEStream {
  // Build URL and headers synchronously isn't possible — use a wrapper
  // that resolves auth before opening the stream.
  let stream: SSEStream | null = null;
  // Callbacks registered before the stream opens are parked here, then replayed.
  let eventCb: Parameters<SSEStream['onEvent']>[0] | null = null;
  let endCb: Parameters<SSEStream['onEnd']>[0] | null = null;
  let errorCb: Parameters<SSEStream['onError']>[0] | null = null;
  const pending: SSEStream = {
    onEvent(cb) { if (stream) stream.onEvent(cb); else eventCb = cb; },
    onEnd(cb) { if (stream) stream.onEnd(cb); else endCb = cb; },
    onError(cb) { if (stream) stream.onError(cb); else errorCb = cb; },
    abort() { stream?.abort(); },
  };

  (async () => {
    const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
    stream = streamFetch(`${baseUrl}/api/chat/message`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        message,
        session_id: sessionId,
        context,
      }),
    });
    if (eventCb) stream.onEvent(eventCb);
    if (endCb) stream.onEnd(endCb);
    if (errorCb) stream.onError(errorCb);
  })();

  return pending;
}

// ── User Identity (v2.2 detection fixes — popup onboarding) ────────────────

export interface BackendUserIdentity {
  displayName: string | null;
  nameVariations: string[];
  emailAliases: string[];
  organizationDomains: string[];
  primaryEmail: string;
  sentBackfillStatus: string | null;
}

export async function fetchIdentity(): Promise<BackendUserIdentity> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/profile/identity`, { headers });
  if (res.status === 401) throw new ApiError(401, 'Token expired.');
  if (!res.ok) throw new ApiError(res.status, `Identity fetch failed: ${res.status}`);
  return JSON.parse(res.body) as BackendUserIdentity;
}

export async function updateIdentity(
  patch: Partial<Pick<BackendUserIdentity, 'displayName' | 'nameVariations' | 'emailAliases' | 'organizationDomains'>>
): Promise<BackendUserIdentity> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/profile/identity`, {
    method: 'PUT',
    headers,
    body: JSON.stringify(patch),
  });
  if (!res.ok) {
    let detail = `Identity update failed: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  return JSON.parse(res.body) as BackendUserIdentity;
}

// ── Pending Actions (user-wide aggregate for NeedsAttentionFeed) ─────────────

export interface PendingThread {
  threadId: string;
  subject?: string | null;
  completionPrompts: CompletionPrompt[];
  openWOOs: BackendCommitment[];
  autoCompleted: BackendCommitment[];
  reminders: BackendCommitment[];
}

interface PendingActions {
  threads: PendingThread[];
}

export async function fetchPendingActions(): Promise<PendingActions> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/gmail/pending-actions`, { headers });
  if (!res.ok) {
    console.warn('[togi] pending-actions fetch failed', res.status);
    return { threads: [] };
  }
  try {
    return JSON.parse(res.body) as PendingActions;
  } catch {
    return { threads: [] };
  }
}

/** Combined thread-open payload — GET /api/gmail/thread-context (rollout 05 P3).
 *  One round-trip for what the sidebar previously assembled from 4 GETs +
 *  pending-actions. */
interface ThreadContextResponse {
  /** Rollout 06 (server ENABLE_DETECTION_STATUS): is a scan working on this thread? */
  detection?: { status: 'running' | 'idle' } | null;
  commitments: BackendCommitment[];
  completionPrompts: CompletionPrompt[];
  pendingClosures: PendingClosuresResponse;
  pendingFollowupDrafts: PendingFollowupDraftsResponse;
  pendingActions: { threads: PendingThread[] };
  generatedAt: string;
}

export async function fetchThreadContext(
  messageId: string,
  threadId?: string | null,
): Promise<ThreadContextResponse> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams({ messageId });
  if (threadId) params.set('threadId', threadId);
  const res = await extensionFetch(
    `${baseUrl}/api/gmail/thread-context?${params.toString()}`,
    { headers },
  );
  if (res.status === 401) {
    throw new ApiError(401, 'Token expired. Please reconnect from the extension popup.');
  }
  if (!res.ok) {
    // 404 = endpoint not deployed on this backend yet — the caller falls back
    // to the 4-call path (useThreadData handles it).
    throw new ApiError(res.status, `Backend error ${res.status}`);
  }
  return JSON.parse(res.body) as ThreadContextResponse;
}

interface CreateWaitingOnPayload {
  title: string;
  counterpartyName?: string | null;
  counterpartyEmail?: string | null;
  dealId?: string | null;
  threadId?: string | null;
  messageId?: string | null;
  dueDate?: string | null;
}

/** Standalone manual WOO — creates an accepted counterparty_commitment + Awaiting task. */
export async function createWaitingOnStandalone(
  payload: CreateWaitingOnPayload
): Promise<{ taskId: string | null; commitmentId: string | null }> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const body = { ...payload };
  if (body.dueDate && body.dueDate.length === 10) body.dueDate = `${body.dueDate}T00:00:00`;
  const res = await extensionFetch(`${baseUrl}/api/commitments/waiting-on`, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `Failed to create waiting-on: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
  try {
    const data = JSON.parse(res.body) as { task?: { id?: string }; commitment?: { id?: string } };
    return { taskId: data.task?.id ?? null, commitmentId: data.commitment?.id ?? null };
  } catch {
    return { taskId: null, commitmentId: null };
  }
}

// ── Token validation (used by popup only — direct fetch is fine) ─────────────

type ValidateResult =
  | { ok: true }
  | { ok: false; reason: 'network'; message: string }
  | { ok: false; reason: 'auth'; message: string };

export async function validateToken(token: string, apiUrl: string): Promise<ValidateResult> {
  try {
    const response = await fetch(`${apiUrl}/api/auth/me`, {
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
    });
    if (response.ok) return { ok: true };
    if (response.status === 401 || response.status === 403) {
      return { ok: false, reason: 'auth', message: 'Token rejected (401). Copy a fresh token from Togi Settings.' };
    }
    return { ok: false, reason: 'network', message: `Server returned ${response.status} at ${apiUrl}` };
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    return { ok: false, reason: 'network', message: `Cannot reach backend at ${apiUrl} — ${msg}` };
  }
}

// ── Rollout 06 — v14 cards (every call below 404s until the server flags are on) ──

/** PATCH /api/commitments/{id}/people — hand off / back to me / owner change on the same row. */
export async function setPeople(
  id: string,
  body: PeopleBody,
): Promise<{ commitment: BackendCommitment; hidden: boolean }> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/people`, {
    method: 'PATCH',
    headers,
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = '';
    try { const d = JSON.parse(res.body)?.detail; if (typeof d === 'string') detail = d; } catch { /* non-JSON body */ }
    throw new ApiError(res.status, detail || `Failed to update people: ${res.status}`);
  }
  const data = JSON.parse(res.body) as { commitment: BackendCommitment; hidden?: boolean };
  return { commitment: data.commitment, hidden: !!data.hidden };
}

/** POST /api/feedback/field-change — best-effort edit feedback (placement). Never throws. */
export async function fieldChange(payload: {
  commitmentId: string; field: string; before?: unknown; after?: unknown; emailId?: string | null;
}): Promise<void> {
  try {
    const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
    await extensionFetch(`${baseUrl}/api/feedback/field-change`, {
      method: 'POST',
      headers,
      body: JSON.stringify(payload),
    });
  } catch { /* feedback is advisory */ }
}

/** POST /api/feedback/flag-edit — "Togi should have known this" on a commitment the user
 *  just edited: flags the latest edit row so it becomes a feedback ticket. */
export async function flagEdit(commitmentId: string): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/feedback/flag-edit`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ commitmentId }),
  });
  if (!res.ok) {
    let detail = `Failed to flag edit: ${res.status}`;
    try {
      const parsed = JSON.parse(res.body);
      if (parsed?.detail) detail = parsed.detail;
    } catch { /* keep default */ }
    throw new ApiError(res.status, detail);
  }
}

/** GET /api/contexts — the user's projects for the Project ▾ select. */
export async function fetchContexts(): Promise<ProjectRef[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/contexts/`, { headers });
  if (!res.ok) return [];
  try {
    const rows = JSON.parse(res.body) as Array<{ id: string; name: string; type?: string | null; dueDate?: string | null }>;
    return rows.map((r) => ({ id: r.id, name: r.name, type: r.type ?? null, dueDate: r.dueDate ?? null }));
  } catch {
    return [];
  }
}

interface OrgMember { name: string; email: string; title?: string | null }

/** GET /api/orgchart — team members for the people select. 404 (no chart) → []. */
export async function fetchOrgchart(): Promise<OrgMember[]> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/orgchart`, { headers });
  if (!res.ok) return [];
  try {
    const data = JSON.parse(res.body) as { members?: OrgMember[] };
    return data.members ?? [];
  } catch {
    return [];
  }
}

/** GET /api/gmail/detection-status — Redis-only poll for the "Checking…" strip. 404 → idle. */
export async function fetchDetectionStatus(messageId: string, threadId: string | null): Promise<'running' | 'idle'> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const params = new URLSearchParams({ messageId });
  if (threadId) params.set('threadId', threadId);
  const res = await extensionFetch(`${baseUrl}/api/gmail/detection-status?${params.toString()}`, { headers });
  if (!res.ok) return 'idle';
  try {
    return (JSON.parse(res.body) as { status?: string }).status === 'running' ? 'running' : 'idle';
  } catch {
    return 'idle';
  }
}

/** A child Task under the card's linked Task ("Subtasks (n) · + Add"). */
export function createSubtask(parentId: string, title: string): Promise<{ id: string }> {
  return createTask({ title, parentId, status: 'needs_attention' });
}

/** POST /api/tasks/{id}/complete — a toggle; used for subtasks. */
export async function toggleTaskComplete(taskId: string): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/tasks/${taskId}/complete`, { method: 'POST', headers });
  if (!res.ok) throw new ApiError(res.status, `Failed to toggle task: ${res.status}`);
}

/** POST /api/commitments/{id}/snooze-followup — the WOO card's nudge date. */
export async function snoozeFollowup(id: string, untilIso: string): Promise<void> {
  const [baseUrl, headers] = await Promise.all([getBaseUrl(), getAuthHeaders()]);
  const res = await extensionFetch(`${baseUrl}/api/commitments/${id}/snooze-followup`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ until: untilIso, mode: 'date' }),
  });
  if (!res.ok) throw new ApiError(res.status, `Failed to set nudge date: ${res.status}`);
}
