# Rollout 05 Handoff — UI Scaling (Sep 12, 2026)

Companion summary for PRs **#16–#22** in the original private repo. Full plan and audit:
`docs/rollout-plans/05-ui-scaling.md`. Backend counterpart: rollout 04
(`docs/rollout-plans/04-api-scaling.md`, deployed to the dev droplet Sep 12).

## What we did

Rollout 04 fixed the server side (scan fan-out, per-user rate limiting, Socket.IO
Redis manager, N+1 removal). Rollout 05 fixes the **client side**: the Chrome
extension and the React dashboard were generating far more requests than the
product needs — five GETs per thread open, two uncoordinated pollers on the same
endpoint, zero client caching, a full-feed refetch after nearly every click, and
a dashboard that shipped one 1.9 MB bundle to every visitor. This rollout cuts
that traffic at the source and adds the load-test harness that proves the
50-concurrent-user target.

| PR | What it does |
|----|--------------|
| #16 | This plan/handoff, the revised 05 doc, and architecture diagrams 07–09 |
| #17 | Locust load-test harness: seed/cleanup scripts, scenario, isolated local stack, dev-droplet runbook |
| #18 | Extension "request diet": per-thread cache, single feed owner, apply-mutation-results, retry policy |
| #19 | Extension structure: data layer extracted into hooks; `dist.zip` built by the build script |
| #20 | Backend `GET /api/gmail/thread-context`: the sidebar's whole thread-open payload in one round-trip |
| #21 | Extension switch to `/thread-context` behind a client flag (with automatic fallback) |
| #22 | Dashboard: route code-splitting, memoized task cards, query-key factory, push invalidation, retry policy |

## How it is scalable

Scaling the UI means one thing: **each additional user must add as little
backend load as possible.** Every change above shrinks the per-user request
footprint rather than adding capacity:

- **Thread open: 4 requests → 1** (#20 + #21), and **0 on a pure-navigation
  reopen within 5 minutes** thanks to the client cache (#18) — any mutation
  clears the whole per-thread cache by design, so the next open refetches.
  Server-side, one auth lookup replaces five.
- **One owner for the pending-actions feed** (#18): the service worker makes the
  single request (only while a Gmail tab is open, per 04's #13) and broadcasts
  the result to every tab. N sidebars no longer mean N duplicate fetches, and a
  mutation updates the feed locally instead of re-downloading the user's entire
  feed.
- **Dashboard renders scale with what changed, not with list size** (#22):
  memoized cards mean completing one task re-renders one card; push
  invalidation means panels refresh when the server says something changed, not
  on a timer or on every mount.
- **Load model** (05 doc): at 100 users these changes take total client traffic
  from ~286 req/min to ~95 req/min — roughly a third — before any server-side
  caching exists.
- The Locust harness (#17) makes the target measurable: 50 simulated extension
  users, real per-user JWTs, mutations included, with hard guarantees that runs
  cost zero Gemini spend and touch no real user's data.

## How it is better than before

| Before | After |
|--------|-------|
| 5 GETs per thread open, refetched even on immediate reopen | 1 GET cold (flag on), 0 on a pure-navigation reopen within 5 min (mutations clear the cache) |
| Badge poller + 15 sidebar refetch sites hitting the same endpoint independently | One single-flight owner; results broadcast; mutations applied locally |
| Every request re-read token + URL from `chrome.storage` (2 IPC round-trips) | Cached in module memory, invalidated on change |
| A rate-limited or offline user saw a silently empty sidebar | One retry honoring `Retry-After`, then the cached payload with a quiet "showing recent data" notice |
| A fast navigation let the old thread's responses overwrite the new thread's state | Out-of-order responses are discarded |
| Hand-made `dist.zip` | Built reproducibly by `build.mjs` |
| Dashboard: one 1.9 MB chunk incl. demo mockups; every card re-rendered on any change; counterparty panels refetched fully on every mount | ~415 KB entry chunk + ~1.1 MB home-route chunk, secondary routes load on demand (home-route vendor split is a follow-up); one change re-renders one card; panels refresh on scan pushes |
| No way to prove a user-count target | Repeatable 50-user Locust run (local validation: 1,874 requests, 0 failures, p95 49 ms, zero AI calls) |

## How it integrates with the API scaling (rollout 04)

The two rollouts are two halves of the same load model, and 05 is built on
04's primitives:

- **Per-user rate limiter (04 #11) ↔ client retry policy (#18).** 04 made 429s
  fair (per user, not per office IP); 05 makes the client respond correctly to
  them (`Retry-After`, stale-cache fallback) instead of rendering an empty
  sidebar. The re-detect 503 storm class of bug is closed from both ends.
- **Socket.IO Redis manager (04 #12) ↔ dashboard push coverage (#22).** The
  scan worker's `email:scanned` emits now reach every dashboard regardless of
  which API worker it's attached to — #22 uses exactly that signal to
  invalidate the counterparty panels, which is why they could drop their
  refetch-on-every-mount without a single backend change.
- **Scan fan-out (04 #9) ↔ load-test harness (#17).** The harness's synthetic
  users are created without Google tokens, which the fan-out path skips
  cleanly (`skipped: no_google_token`) — that's what guarantees a load test can
  never trigger Gmail or Gemini work.
- **`/thread-context` (#20) is the landing site for 04's Phase 3.** 04 deferred
  the Redis read-through cache; the new endpoint is pure aggregation today, and
  the cache slots in behind it later with **zero client change**. Until then
  the endpoint still pays for itself (1 round-trip, 1 auth lookup).
- **04 #13 already shipped two of 05's items** (badge poll gated on a Gmail
  tab; duplicate pending-actions fetch removed). The 05 doc and PRs pick up
  exactly where that left off — no double implementation.

## What happens next

1. Review + merge. Extension stack in order **#18 → #19 → #21** (delete each
   branch after merge so GitHub retargets the next PR). #16/#17/#20/#22 are
   independent.
2. Deploy merged `dev` to the droplet (#20 must be live before the client flag
   is enabled). E2E with the two test accounts, then flip
   `togi_thread_context_enabled` default ON and ship the new dist to pilots.
3. The **holistic load test**: UI + API scaling together, 50 users, on the dev
   droplet per `loadtest/README.md` (announced window; temporary nginx
   raise/revert; seed → run → verify `model_invocations` unchanged → cleanup).
   Results recorded in `docs/architecture/scaling/README.md` and the 05 doc.

Deliberately deferred: full Sidebar component split and the 28-function api.ts
helper (pure churn right now — see #19); server-side read cache (04 P3);
OAuth-based token handoff replacing the manual JWT paste (separate rollout).
