import { QueryClient } from '@tanstack/react-query';

/** Status-aware retry (rollout 05 P4): never retry a 4xx — the answer won't
 *  change — except 429, where the server explicitly asks us to come back
 *  (axios interceptor already toasts it). 5xx/network keep one retry. */
function retryUnlessClientError(failureCount: number, error: unknown): boolean {
  const status =
    (error as { response?: { status?: number } })?.response?.status ??
    (error as { status?: number })?.status;
  if (typeof status === 'number' && status >= 400 && status < 500 && status !== 429) {
    return false;
  }
  return failureCount < 1;
}

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 60 * 5, // 5 minutes
      gcTime: 1000 * 60 * 30, // 30 minutes (formerly cacheTime)
      retry: retryUnlessClientError,
      retryDelay: (attemptIndex) => Math.min(1000 * 2 ** attemptIndex, 10_000),
      refetchOnWindowFocus: true,
      refetchOnReconnect: true,
    },
    mutations: {
      retry: 0,
    },
  },
});

// Query keys — the single source of truth. Never inline a string-literal key:
// invalidation relies on these being shared identifiers.
export const queryKeys = {
  tasks: ['tasks'] as const,
  task: (id: string) => ['tasks', id] as const,
  awaitingDetail: (taskId: string) => ['awaiting-detail', taskId] as const,
  commitmentDisplay: (id: string) => ['commitment-display', id] as const,
  contexts: ['contexts'] as const,
  orgchart: ['orgchart'] as const,
  suggestions: ['suggestions'] as const,
  commitments: ['commitments'] as const,
  drafts: ['drafts'] as const,
  recap: (date?: string) => ['recap', date || 'today'] as const,
  user: ['user'] as const,
  analytics: (weeks: number) => ['analytics', weeks] as const,
  meetings: (weekStart?: string) => ['meetings', weekStart || 'current'] as const,
  emailThread: (threadId: string) => ['emailThread', threadId] as const,
  feedbackAccess: () => ['feedback', 'access'] as const,
  feedbackTeam: () => ['feedback', 'dashboard', 'team'] as const,
  feedbackTicket: (feedbackId: string, part: 'cases' | 'comments' | 'events' | 'attachments') =>
    ['feedback', 'dashboard', 'ticket', feedbackId, part] as const,
  feedbackDashboard: (filters: Record<string, unknown>) => ['feedback', 'dashboard', filters] as const,
  feedbackDashboardRow: (feedbackId: string) => ['feedback', 'dashboard', 'row', feedbackId] as const,
  feedbackDashboardStats: (since?: string, until?: string) => ['feedback', 'dashboard', 'stats', since ?? null, until ?? null] as const,
  feedbackDashboardUsers: () => ['feedback', 'dashboard', 'users'] as const,
  feedbackReplays: (feedbackId: string, callSite: string) =>
    ['feedback', 'replays', feedbackId, callSite] as const,
  feedbackReplayModels: () => ['feedback', 'replay-models'] as const,
  // Counterparty surfaces (folded in from ad-hoc literals — rollout 05 P4)
  completionPrompts: ['completion-prompts'] as const,
  cadenceDefaults: ['cadence-defaults'] as const,
  counterpartyClosures: ['counterparty-closures'] as const,
  followupDrafts: ['followup-drafts'] as const,
  followupDefaultPref: ['followup-default-pref'] as const,
  reviewQueue: (segment?: string, page?: number) =>
    segment === undefined ? (['review-queue'] as const) : (['review-queue', segment, page ?? 0] as const),
  counterpartyDashboard: ['counterparty-dashboard'] as const,
};
