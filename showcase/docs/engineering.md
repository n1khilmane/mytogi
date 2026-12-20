# Engineering

## LLM changes are deploys: prompt versioning and eval gates

Every prompt has a version string, for example `detect_v2_10_depkeys_ownership`. Every Gemini call logs that version together with tokens, latency and success. We shipped **10 detection prompt versions** in production. Each change had to:

1. **Bump the prompt version.**
2. **Pass every gate-specific eval runner at 100%.** The runners cover actor attribution, outbound delegation, WOO responsibility and ownership, completion cancellation, and third-party completion.
3. **Hold or beat the baseline on the golden-set eval.** That eval is labelled from production feedback: accepted is a true positive, dismissed is a false positive, and "Togi missed this" is a false negative. A human then verifies the labels.
4. **Ship dark behind a feature flag,** and switch on only once the live eval passes.

The prompt lessons we'd carry anywhere:

- **Worked examples beat rules.** For stubborn failures, a worked example of the exact failing case worked where prose rules lost to greedy decoding.
- **The model emits what the JSON example shows.** A field missing from the example was omitted about two thirds of the time.
- **Reasoning fields prime the model.** A `*_reason` sibling field flipped ambiguous verdicts.
- **Examples must be emission-neutral.** If an example leans one way, the model copies the lean.

## Testing

We tested in two layers.

**L1: pytest.** 1,187 backend tests run against real Postgres, with a savepoint per test. A **replay harness** feeds recorded Gmail messages and recorded Gemini responses through the real scan path, so whole pipeline behavior is tested deterministically and without LLM spend.

**L2: an eval runner on the real model.** It is capped by `--budget-usd`, and a full run cost about $0.50. It runs against golden JSONL sets harvested read-only from production.

The agent service also has a **tenant-isolation test**. It runs every tool as user A with arguments that target user B, and statically checks that every raw query is scoped to the user.

**An honest number.** L2 detection precision on the golden set sat around 0.47 to 0.50 and never reached our 0.8 target. Part of the gap was stale labels. Part of it was real.

## Scaling on a 2 GB box

An audit before onboarding more users found these problems:

- One Celery worker scanned every user serially, every 30 s.
- Postgres was holding about 90 connections against a limit of 100.
- Opening one thread in the extension fired 5 GETs, plus a once-a-minute badge poll.
- There were N+1 queries.
- Socket.IO had no Redis manager, which was already broken with 2 workers.

We fixed them in two rollouts, 16 PRs in total:

- **API and Celery.** Scans fan out as one task per user on a dedicated queue. We added a per-user Redis rate limiter, `AsyncRedisManager` for Socket.IO, and removed the N+1 queries.
- **Clients.**
  - The extension got a request diet: a 5-minute cache that serves stale data while revalidating, a single-flight service worker, and one retry that honours `Retry-After`.
  - A new aggregate endpoint replaced the four calls made per thread.
  - All 11 dashboard routes became lazy-loaded, which cut the entry bundle from 1.9 MB to 415 KB.

**Result.** Modelled client load at 100 users dropped from about 286 to about 95 requests per minute.

## Load test

We used Locust, with one simulated user per extension user: thread opens, badge polls, dashboard reads, and a write about once a minute. The synthetic users had no Google tokens, so no scan could ever pick them up, and every endpoint was scoped to the user.

| Run | Users × time | Requests | Failures | Latency |
|---|---|---|---|---|
| Local, Gemini mocked | 50 × 5 min | 1,874 | 0 | p95 49 ms |
| Production droplet over WAN | 50 × 10 min | 3,535 | 0 | p50 ≈ 300 ms, p95 ≈ 390 ms (WAN floor ≈ 258 ms) |

During the droplet run, Postgres peaked at 17 connections. The count of model invocations was identical before and after, so no LLM calls leaked from the test. Real accounts were untouched.

## Security review before release

Before we would onboard an outside company, we audited our own production system: host, Docker, nginx, Postgres and Redis, plus the code. We read only system catalogs and aggregate counts, and never user rows.

**What was already right:**

- A default-deny firewall, with the database and Redis never exposed.
- Key-only SSH.
- TLS 1.2 and 1.3 only, with HSTS preload.
- Containers that are non-root and unprivileged.
- bcrypt passwords and CSRF-safe OAuth state.

**What blocked release, and what we did about it:**

| Blocker | Fix |
|---|---|
| OAuth tokens stored in plaintext, because the fix was on an unmerged branch | Fernet encryption at rest, revocable sessions, then rotating the stored tokens |
| The app connected to Postgres as a superuser, with `trust` auth | Least-privilege roles and SCRAM-SHA-256 |
| No scheduled backups | TODO(Anish/Nikhil): was this ever fixed? |
| No account deletion | An account-deletion path |
| The agent could read across tenants | A tenant-isolation test that runs in CI |

**Lesson.** Security work that sits on a feature branch protects nobody. Track "merged and deployed", not "written".

## How we shipped

Each larger change got a numbered rollout plan written before any code: the detection test suite, codebase cleanup, database cleanup, API scaling, UI scaling, the UI redesign, UI v4, and an October bug-fix round. Big features landed as **stacked PRs**: one concern per PR, merged in order, with review fixes pushed to each PR rather than merged forward. New behavior shipped dark behind flags, and every flag had a documented kill switch.

Guardrails in CI caught a lot before review:

- `ruff` (blocking)
- `vulture` and `knip` for dead code
- `deptry` for unused and missing dependencies
- ESLint with `no-unused-vars` set to error
