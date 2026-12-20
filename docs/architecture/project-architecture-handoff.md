# Project Architecture — handoff (Oct 2026)

Implements the commitment architecture from Jordan's handoff package (`Togi Commitment Architecture - Handoff Spec`, `Togi Architecture Explorer`, `Togi Functionality Improvements`): every commitment belongs to one **Initiative** (relationship / project / operation), carries **holder / owed to / requested by**, and the judgment fields **domain / subtype / layer / mode**. Status, timings and every roll-up are **derived from History, never stored**.

Everything ships **shadow**: additive schema, nothing user-facing changes, no live code path touched except one flag-gated, savepointed header-capture hook in the Gmail scan. The shadow jobs and the read-only `/api/architecture/*` API are **on by default** (kill switches below); the Gemini classifier stays off until its eval gate passes. Infra: `docker-compose.prod.yml` gains the always-on `celery-architecture-worker` (solo pool, 256 MB) and `.env.prod.example` documents the four `ARCHITECTURE_*` settings.

## PR map (merge in order — each is stacked on the previous)

| # | Branch | Contents |
|---|---|---|
| 1 | `feature/arch-1-schema` (#58) | `initiatives`, `architecture_history`; Person + Commitment nullable columns; taxonomy; History write path |
| 2 | `feature/arch-2-derived` (#53) | Pure derived layer: delivery status (on time / late / late-blocked / slipped / dropped / withdrawn), timings, My commitments, Waiting on others, Decide queue, initiative status chain. Replays the 6 verified worked examples |
| 3 | `feature/arch-3-people-org` (#54) | `organizations` + `users.organizationId`; internal/external; Person seeding from org chart + profile; `ARCHITECTURE_SHADOW_ENABLED`; `sync_people` task |
| 4 | `feature/arch-4-projector` (#55) | Shadow projector: live commitments → parties, lifecycle History, initiative (context link / thread sibling); `project_commitments` task |
| 5 | `feature/arch-5-shadow-rules` (#56) | `architecture_messages` (From/To/Cc) + Gmail capture hook; CC-only and fan-out verdicts; waiting-on proposals |
| 6 | `feature/arch-6-classifier` (#57) | Gemini classifier (domain/subtype/layer/mode + initiative), `ARCHITECTURE_CLASSIFIER_ENABLED`, eval set + precision-gate runner |
| 7 | `feature/arch-7-read-api` (#59) | `/api/architecture/*` read API behind `ARCHITECTURE_API_ENABLED`; this doc |

Migrations chain `e5a1c7d93b20 → d4e5f6a7b8c9 → e5f6a7b8c9d0 → f6a7b8c9d0e1`; all additive, all reversible.

## Flags

| Flag | Default | Effect when on |
|---|---|---|
| `ARCHITECTURE_SHADOW_ENABLED` | **on** | Gmail scan captures To/Cc; beat sends `sync_people` (6h) + `project_commitments` (10 min) to the `architecture` queue, consumed only by `celery-architecture-worker` (`docker-compose.prod.yml`, always started). Set `false` in `.env.prod` to stop; api, worker and beat must restart (`up -d`) because the beat schedule is fixed at import time |
| `ARCHITECTURE_API_ENABLED` | **on** | `/api/architecture/*` answers (auth required) instead of 404. Read-only |
| `ARCHITECTURE_CLASSIFIER_ENABLED` | off | beat runs `classify_commitments` (1h, ≤ `ARCHITECTURE_CLASSIFIER_BATCH`=50 per user). Shares Gemini quota with live detection — enable only after `tests/run_architecture_classifier_eval.py` passes the Domain/Mode gate |

## Non-breaking guarantees (each covered by a test)

- Initiatives never live in `contexts` (every context is listed by `GET /contexts` and the review-queue / Gate A lists, swept by the hourly active-state job and read by the cadence resolver; post_processor reuses contexts by counterparty).
- Projector/classifier write architecture columns via Core UPDATE only — live columns and `commitments.updatedAt` untouched.
- `PersonEntity.identities` never set (read by the live completion gate).
- Capture hook: no-op when flag off; SAVEPOINT + swallow, so a failure can't abort the scan transaction.
- Shadow jobs isolate users (commit per user) and commitments (SAVEPOINT per row); one failure never stops the rest; never raise.
- Shadow tasks run on their own `architecture` queue with a Redis lock per task (no overlapping runs); a partial unique index allows one History "created" event per entity.
- Classifier calls the model first and writes afterwards — no live row is touched while a Gemini call is in flight.
- Every new FK column is indexed (SET NULL deletes never seq-scan); migrations set `lock_timeout = 5s`.
- Manager view needs both sides to agree: the manager's org chart lists the report AND the report's own org chart puts the manager in their chain.

## Known effects once `ARCHITECTURE_SHADOW_ENABLED` is on

- `person_entities` gains rows for every org-chart member and commitment party. Two live readers notice: `role_inference.ensure_role` starts caching the inferred role on those rows (fewer LLM calls, same result), and the `counterpartyKindOverride` endpoint (`routes/commitments/meta.py`) now persists for people it previously ignored. Judged acceptable; the alternative is a separate person table.
- Each scanned email adds one SAVEPOINT + INSERT into `architecture_messages`; no retention yet (one row per email).
- With the classifier on, every call is logged to `model_invocations` (`callSite = architecture_classifier`, one row per commitment per run, linked by `commitmentId`), so its Gemini spend sits next to live detection's.

## Suggested rollout

1. Merge 1–7 in order; `scripts/deploy.sh` (runs `alembic upgrade head` → `f6a7b8c9d0e1`, recreates every service including the new `celery-architecture-worker`). No `.env.prod` change needed.
2. Verify: `docker compose -f docker-compose.prod.yml logs -f celery-architecture-worker` shows `architecture_shadow_done` for `sync_people` (first beat tick) and `project_commitments` (within 10 min); `GET /api/architecture/stats` with a user JWT shows the counters growing. The first `project_commitments` runs work through the backlog `BATCH` rows per user per run.
3. Hand-check initiatives / waiting-on proposals / CC-only verdicts against real mail for a week.
4. Run `tests/run_architecture_classifier_eval.py`, then `ARCHITECTURE_CLASSIFIER_ENABLED=true` in `.env.prod` with a small batch and `up -d`.
5. Kill switch: `ARCHITECTURE_SHADOW_ENABLED=false` (and/or `ARCHITECTURE_API_ENABLED=false`) in `.env.prod`, `up -d`. Tables stay; nothing reads them.

## Open items (to discuss before building)

**Product decisions (Jordan)**
- "My team" in initiative status is implemented as *same function* (team → function map). The only reading that fits worked examples 1–6 (Sales Ops ← Sales = my team; Sales ← Management = another team). Confirm.
- Sixth initiative status `unclaimed` (group ask nobody claimed) — not in the spec's five values. Confirm or map elsewhere.
- Default due dates per subtype (spec: numbers set in the pilot) — not implemented yet.
- Domains/subtypes for non-Commercial functions (spec: placeholders).
- People-layer visibility rules (parked in spec).

**Not built yet**
- **UI**: Initiatives page + Commitments / Waiting on others views (web dashboard and/or extension sidebar) on top of the read API. Decide web vs extension first.
- **Nudge detection** ("any update?" attaches to the existing commitment as a nudge): needs a judgment to tell nudges from thank-yous — fold into the classifier or detection.
- **Acknowledged / nudge / due-changed events**: the projector writes `acknowledged` only for self-promises and never writes `nudge` or `due_changed`, so response time, nudge count and agreed-move-vs-slip stay empty until live reply / follow-up / deadline-edit events are mapped into History (`derived.py` already reads them).
- **CC claim**: a CC'd person replying to claim the task becomes holder.
- **Group asks / shared inbox** → holderless commitment + "unclaimed after a few days" alert.
- **Owner fallback** by territory, then responsibilities, when an ask lands on nobody; owner-unconfirmed alert.
- **Alerts** generally (ownerless initiatives, unclaimed group asks, open commitments on a lost deal).
- **Dropped vs withdrawn** mapping from live dismissals (the live row can't tell them apart today).
- **Party/product initiative matching** beyond exact name/alias (projector only links via live context or thread; classifier matches exact names).
- **HubSpot deal/company sync** (future feature): relationship status mirrored from CRM, CRM name replacing the display name, "create the deal?" prompt.
- **Analytics** (reliability, displacement, load by requester, recurrence misses, idea latency) — derived functions exist for some; no endpoints yet.
- **Calendar surface**: presence-at-a-fixed-time commitments as tentative calendar blocks.

**Technical follow-ups**
- Retention for `architecture_messages` (and a batch insert instead of one per email).
- Capture misses messages the scan commits before the hook: empty-body inbound, user-authored inbound, and budget-exhausted inbound/sent (`_mark_processed_without_llm`) — no To/Cc verdict for those.
- `resolve_organization` joins an existing org through the user-editable `User.organizationDomains`; a user who declares another company's domain joins its org (exposure bounded by the two-sided manager check). Prefer the authenticated email domain, or verified org domains, before anything cross-user ships.
- Classifier shares Gemini quota with live detection; consider a separate key or off-peak schedule before raising the batch. A timed-out call's thread keeps running until Gemini answers.
- Manager view without per-user org charts needs an org-admin role and verified org domains (`organizationDomains` is user-editable today).
- Read model windows to open + last 90 days; add pagination before large accounts use the API.
- No end-to-end migration test in CI (conftest uses `create_all`); the chain was verified manually up → down → up with `alembic check` showing no drift.
- No labelled Lumen data yet: the eval set is the spec's 11 verified + 8 candidate examples. Replace with real corrections (History rows with `actorType = person`).
