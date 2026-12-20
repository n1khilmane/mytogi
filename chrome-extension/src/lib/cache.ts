/**
 * Thin per-thread response cache for the sidebar's thread-open GETs.
 *
 * Keyed by messageId; 5-min TTL; serve-cached-then-revalidate (the Sidebar
 * shows a cache hit instantly and still refetches in the background).
 * Deliberately hand-rolled, not TanStack Query — ~40 lines vs ~13 KB gzip in
 * a content bundle that cannot be code-split. Revisit in the P2 refactor if
 * invalidation grows hairy (decision recorded in 05-ui-scaling.md).
 *
 * Invalidation: api.ts clears the whole cache on every mutation (POST/PATCH/
 * DELETE) — one choke point instead of 20 per-handler calls. The cache
 * therefore only ever serves pure-navigation reopens, which is the target.
 */
import type {
  BackendCommitment,
  CompletionPrompt,
  PendingClosuresResponse,
  PendingFollowupDraftsResponse,
} from './api';

export interface ThreadPayload {
  suggestions: BackendCommitment[];
  prompts: CompletionPrompt[];
  closures: PendingClosuresResponse;
  followups: PendingFollowupDraftsResponse;
}

const TTL_MS = 5 * 60 * 1000;

const store = new Map<string, { at: number; data: ThreadPayload }>();

// Bumped on every invalidate(). A load() captures it before fetching and
// discards its result when it moved — an in-flight fetch that started before
// a mutation must not re-populate the cache with pre-mutation data.
let generation = 0;

export const threadCache = {
  get(messageId: string): ThreadPayload | null {
    const entry = store.get(messageId);
    if (!entry) return null;
    if (Date.now() - entry.at > TTL_MS) {
      store.delete(messageId);
      return null;
    }
    return entry.data;
  },

  set(messageId: string, data: ThreadPayload): void {
    // ponytail: a partially-degraded payload (a soft endpoint returned [] on
    // failure) can be cached for one TTL; retry-at-transport makes this rare
    // and it self-heals on the next revalidate.
    store.set(messageId, { at: Date.now(), data });
  },

  invalidate(): void {
    store.clear();
    generation++;
  },

  generation(): number {
    return generation;
  },
};
