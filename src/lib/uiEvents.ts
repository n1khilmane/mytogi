/**
 * UI usage events (UI v4): which buttons people actually use, so we can keep iterating as
 * users onboard. Buffered and sent in batches to POST /api/telemetry/ui-events; failures
 * are dropped silently — telemetry never blocks or breaks the UI.
 */
import axios from 'axios';
import { apiClient } from '@/lib/api';

// Bare axios (not apiClient) so the shared error interceptor never toasts on a telemetry
// failure — offline, a 404 before the route ships, a 401 on logout, a 5xx.
function post(events: UiEvent[]) {
  let token: string | null = null;
  try { token = localStorage.getItem('auth_token'); } catch { /* private mode */ }
  if (!token) return Promise.resolve();
  return axios.post('/api/telemetry/ui-events', { events }, {
    baseURL: apiClient.defaults.baseURL,
    headers: { Authorization: `Bearer ${token}` },
    timeout: 10_000,
    validateStatus: () => true,
  });
}

export interface UiEvent { name: string; props?: Record<string, unknown>; at: string }

const MAX_BATCH = 50;
const FLUSH_MS = 5000;
const buffer: UiEvent[] = [];
let timer: ReturnType<typeof setTimeout> | null = null;

export function flushUiEvents(): Promise<void> {
  if (timer) { clearTimeout(timer); timer = null; }
  if (!buffer.length) return Promise.resolve();
  const events = buffer.splice(0, MAX_BATCH);
  const sent = post(events).then(() => undefined, () => undefined);
  if (buffer.length) schedule();
  return sent;
}

function schedule() {
  if (!timer) timer = setTimeout(() => { void flushUiEvents(); }, FLUSH_MS);
}

/** Record a named UI action, e.g. `trackUiEvent('v4.sort.move_all_top', { n: 3 })`. */
export function trackUiEvent(name: string, props?: Record<string, unknown>): void {
  buffer.push({ name, ...(props ? { props } : {}), at: new Date().toISOString() });
  if (buffer.length >= MAX_BATCH) void flushUiEvents();
  else schedule();
}

if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', () => { void flushUiEvents(); });
}

/** Test hook. */
export function _pendingUiEvents(): UiEvent[] { return buffer; }
