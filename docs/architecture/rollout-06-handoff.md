# Rollout 06 Handoff — Sidebar + Detail-Panel Redesign (Oct 2, 2026)

Companion summary for PRs **#43–#52** in the original private repo. Full plan, audit and the
spec → data map: `docs/rollout-plans/06-ui-redesign.md`. Design source of truth:
`UI Upgradation/final design UI gmail overlay and detailed cards 20260920.pdf`
("Full set v14"; HTML source `Togi Commitment Spec.dc.html`, DEVELOPER KEY at the end).

## What we did

The Gmail sidebar card, the "Checking…" strips, the Accept ▾ placement tray and the
dashboard's two detail panels now render the v14 spec on the data the product already
has, plus the small backend surface the spec needed (holder / owner, area, project due,
subtasks, source-thread count, a detection-running signal, one people endpoint, one
generic feedback endpoint). Everything is flag-gated — the old UI is what ships until the
flags flip — and the extension's `Sidebar.tsx` went from 2,117 lines to under 1,000 on the
way.

| PR | Phase | What it does |
|----|-------|--------------|
| #44 | P1 | The rollout doc: audit, locked decisions, spec → data map, phases, E2E checklist, open questions |
| #43 | P2 | Extension dead code out (`EditPanel`, priority/rank plumbing, unused utility CSS); SSE typed; `tsc` 16 → 0 and blocking in CI |
| #45 | P3 | `Sidebar.tsx` split into `SidebarHeader`, `SidebarDialogs`, two `sections/`, `useRedetect`, `useReplyChecking`, `feedThreads`; behaviour-neutral |
| #46 | P4 | `ui/` kit (tokens, primitives, Popover, DatePicker) + `cards/CommitmentCard` for all 12 states on today's backend; Accept ▾ tray + position chooser; Dismiss ▾; Edit dialog; client flag `togi_ui_v14` |
| #47 | P5 | Backend `ENABLE_UI_V14`: migration (`commitments.area`, `contexts.dueDate`), display enrichment + Task overlay, `PATCH /commitments/{id}/people`, `GET /{id}/display`, `POST /feedback/field-change`, Task write-through, activity actors |
| #48 | P6 | Backend `ENABLE_DETECTION_STATUS`: Redis marker while a scan works on a thread → `thread-context.detection` + `GET /gmail/detection-status` |
| #49 | P7 | Extension wired to P5/P6: who-strip people select, hand off / back to me, project + area selects, nudge date, subtasks row, checking strips, evidence line |
| #50 | P8 | Rest of the sidebar on the same tokens; seven hand-rolled modal shells → one `Modal`; feed WOO items use the v14 card |
| #51 | P9 | Dashboard: one 380px `CommitmentPanel` for both detail-panel hosts behind localStorage `togi_ui_v14` |
| #52 | P10 | This handoff, directory `CLAUDE.md`s, manifest 1.6.0 |

## What the user gets

| Before | After (flags on) |
|--------|------------------|
| Purple glow card, "N/A" score pill, brain "why", 9-icon action row, drag-to-rank modal | White card, 3px urgency bar (red past-due · amber awaiting · grey), stage pill, who-strip (hand holder → shield owner, indigo = you), 2-col context grid, three actions |
| Accept = one button; placement = separate "Reorder" pill + wheel | Accept main = unordered; ▾ = inset tray "Pin as #1 · Choose position…" with a typed slot number; "#n ▾" chip on the accepted card reopens it |
| Who holds / owns the commitment was implicit in `outputClass` | Explicit holder / owner with a people select; Hand off turns a commitment into a waiting-on (Task → Awaiting) and Back to me reverses it; every change is logged and fed back |
| Nothing in the sidebar while detection runs; a received mail could look ignored | "Checking…" strip while the scan works on the thread, "Nothing new" when it finishes empty, "Checking… your last reply, for completion" on accepted cards |
| Completed cards lost the description | Evidence line: "Closed from your / their reply — “snippet”" with ↗ to the closing message |
| Dashboard panels: 360px, DM Sans, a "context card" + labelled rows, Chat tab, never-populated Kit plan | 380px, same DOM order as the card, status menu in the pill, who-strip, context grid (project ▾, area ▾, source + count, link, due / exp., estimate / nudge / proj.), Subtasks (yours) / Activity (WOO) |
| Seven copies of the dialog shell in the extension; 7 `TOGI_PURPLE` constants | One `Modal`, one `tokens.ts` |

## How it is built

- **Flags = kill switches, on by default.** Backend `ENABLE_UI_V14` (display enrichment,
  Task overlay, people / display / field-change routes — 404 when `false`) and
  `ENABLE_DETECTION_STATUS` (marker writes in the scan worker; `/detection-status` 404
  when `false`). Client: extension `chrome.storage.local.togi_ui_v14`, dashboard
  `localStorage.togi_ui_v14`, both on unless set to `false`. The clients degrade when the
  backend flags are off: people derived from `outputClass`, project / nudge / proj. cells
  read-only, no strips. All four go away with P11.
- **No new tables.** Two nullable columns; holder / owner are derived
  (`outputClass` + `Commitment.ownership`); hand-off flips the same row and its Task
  (`status=pending`, blocker flags) — the Ch2/Ch3 closure pipeline picks it up unchanged.
- **Placement stays an integer** (`Task.agendaOrder`). The spec's bucket + float ordinal
  and the Today | Week toggle were dropped (locked decision 3).
- **Detection-running signal** is a 180 s Redis key per (user, thread) set around the
  scan-worker's detection calls. Known gap: the ≤ 30 s before the scan tick picks a
  received mail up has no marker.
- **One `commitment_response.to_display_list`** feeds the extension feed, thread-context
  and the dashboard's `/display`; the Task is the source of truth once accepted (title,
  description, due, reminder, estimate, link, notes, area) and `PATCH /commitments/{id}`
  writes through to it under the flag.

## What happens next

1. **Merge order.** Docs #44 any time. Backend **#47 → #48**. Extension **#43 → #45 →
   #46 → #49 → #50 → #52** (delete each branch after merge so GitHub retargets the next).
   Dashboard #51 after #47 is deployed (it works without it, read-only cells).
2. **Deploy `dev`** to the droplet with `scripts/deploy.sh` (runs `alembic upgrade head`,
   rev `e5a1c7d93b20`, recreates api + workers). Everything is on by default; no env
   entry needed. Dashboard redeploys itself on the push to `dev`.
3. **Verify**: `python backend/scripts/smoke_ui_v14_local.py --base https://app.togi.example
   --token <test-account jwt>`; then the 15-step E2E checklist in the 06 doc with the two
   test accounts (non-gmail counterparty for the completion steps). Kill switch if
   something is wrong: `ENABLE_UI_V14=false` / `ENABLE_DETECTION_STATUS=false` in
   `.env.prod` + restart, or `togi_ui_v14: false` on a client.
4. **Ship the extension**: `npm run build` → `dist.zip` to the founders (load unpacked);
   tag `ext-v1.6.0` → the publish workflow uploads it as a store draft.
5. **P11**: delete `SuggestionCard`, `WaitingOnCard`, `ReorderWheel`, `OwnershipInfo`,
   `lib/ownership.ts`, `lib/priorityColor.ts`, `content/styles.css`, the old dashboard
   panel bodies, and all four flags; knip clean, tsc 0.

Not verified by the author: anything rendered in Gmail or a browser, the droplet
deploy, and the E2E list — every PR's "Not verified" section says what to look at.
Deliberately deferred: the Settings toggle for the client flag, `InlineFields`
variants, the Tailwind `v14.*` namespace, the Chat tab in the v14 panel, and the
twelve open questions at the end of the 06 doc (trash semantics, `thread_has_completed`
gate for WOOs, `Context.dueDate` producer, project-select filtering, area palette,
"queued" detection state, restoring the prior counterparty after back-to-me).
