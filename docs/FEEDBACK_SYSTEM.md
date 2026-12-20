# Togi Feedback Capture & Prompt Refinement

Team reference for what the feedback system does, how it's wired, and how we plan to use it to make Togi's detection better over time.

> **Scope:** this doc covers capturing feedback and using it to improve prompts. How the team works the queue (statuses, tickets, board, New limit, grouping, flagged edits) is specified in [`specs/feedback-tracker/`](specs/feedback-tracker/), which supersedes the dashboard sections below where they differ.

---

## Why this exists

Commitment detection (the AI step that turns an email into "here's a task") is inconsistent. Sometimes it flags non-commitments. Sometimes it misses the obvious one. Sometimes the title is off and users rewrite it.

Until now we had no way to tell *which* cases the model got wrong or *why* users disagreed. Dismissals were a single timestamp; edits were invisible; misses weren't tracked at all.

So we built a system to:

1. **Capture structured feedback** every time a user dismisses, edits, or reports a missed commitment.
2. **Surface it on a dashboard** so anyone on the team can eyeball failure patterns.
3. **Use it as the raw material** for eval sets and prompt iteration — grounded in real user data, not vibes.

---

## What you see (user-facing)

### In the Gmail extension sidebar

| Action                     | What happens                                                                                               |
| -------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Click **×** (dismiss)      | Dialog opens: pick a reason + optional free-text. "Skip" also allowed — that records a silent dismiss.     |
| Click **✎** (edit)         | Existing edit panel. No extra dialog — whatever you change is treated as implicit feedback (see below).    |
| Click **✓** (accept)       | If you edited first, the diff between AI's proposal and your version is captured automatically.            |
| "Togi missed a commitment" | Shown only when Togi returned **zero** suggestions for this email. Opens a dialog: reason + required text. |
| Wand icon (re-detect)      | Re-runs the full pipeline on the current email. Runs async — you can navigate to other emails while it processes. |

### On the web app

Nav link: **Feedback** → `/dashboard/feedback`.

- Top: aggregate cards (total, top failure stage, edit rate, top reporter)
- Filter bar: user / type / failure stage / reason / date range
- Scrollable list: each row shows title, reason badge, user, source email, relative time
- Click any row → side panel with full detail: the AI's original suggestion, the user's edit diff (before/after side-by-side), the reason + text, flags, and an inline preview of the source email thread

Nav link: **Review Missed** → `/review/missed`. Lists zero-detection emails from the last 7 days so you can hand-report misses the UI didn't surface at the time.

---

## What we capture

### Three feedback types

| Type               | Trigger                                                           | Signal this provides                                          |
| ------------------ | ----------------------------------------------------------------- | ------------------------------------------------------------- |
| `dismiss`          | User clicks dismiss on a suggestion                              | The AI flagged something the user rejected                    |
| `edit`             | User accepts with overrides (title / description / due / priority) | The AI was directionally right but got the details wrong     |
| `false_negative`   | User reports a missed commitment on a zero-detection email       | The AI missed something it should have flagged               |

Post-accept edits (i.e. editing a task *after* it's been accepted into your task list) are **not** captured — that's the user reshaping their own work, not correcting the model.

### Reason categories

For `dismiss`:

| Category            | Maps to failure stage |
| ------------------- | --------------------- |
| `not_a_commitment`  | detection             |
| `not_mine`          | detection             |
| `too_vague`         | detection             |
| `wrong_due_date`    | detection             |
| `already_done`      | dedup                 |
| `duplicate`         | dedup                 |
| `low_priority`      | scoring               |
| `other`             | unknown               |

For `false_negative`: `missed_deadline`, `missed_question`, `missed_assignment`, `missed_followup`, `other`.

The **failure stage** field is the most useful handle for aggregation — it tells us *which stage of the pipeline* produced the error (detection / scoring / dedup / kill_filter), which tells us which prompt to fix.

### Data stored per feedback row

Table: `suggestion_feedback`. Each row captures:

- `feedbackType`, `reasonCategory`, `reasonText`, `failureStage`
- `editDiff` (JSON: `{field: {before, after}}`) — only for edit type
- `originalSuggestion` (JSON) — **full snapshot** of the AI's proposal at feedback time. Survives even if the suggestion row is later deleted.
- `commitmentType`, `flags` — denormalized from the detector's output, lets us slice by commitment class
- Links to `suggestionId` / `emailProcessedId` / `meetingProcessedId` where applicable
- `userId`, `createdAt`

See `backend/app/models.py` (`SuggestionFeedback`) for the full schema.

### Model invocation capture

Every commitment-detection and priority-scoring Gemini call also writes a row to `model_invocations`. This is the *input side* of the feedback loop — `suggestion_feedback` tells us what the user thought of the output, `model_invocations` tells us what the model was asked and what it actually said.

Per row:

- `callSite` — `detect_commitments` or `score_commitment`
- `promptVersion` — bumped manually in the same commit as any prompt edit (`detect_v1`, `score_v1`)
- `promptText` — the rendered prompt string after template substitution (TEXT, soft-capped at 32KB)
- `responseText` — the raw `.text` from Gemini before JSON parsing
- `modelName`, `latencyMs`, `promptTokens`, `responseTokens` — telemetry
- Linkage: `emailProcessedId` / `meetingProcessedId` for detection rows, `commitmentId` for scoring rows
- `runType` — `production` for the live pipeline, `manual_replay` for dashboard A/B runs (see "Compare across models" below)
- `parentInvocationId` — replays point back to the original production row

Capture is wired at the call sites (`detect_commitments`, `score_and_persist`) rather than inside the Gemini wrapper, so a single 429-retry round still produces one logical row per invocation. Skipped when `MOCK_GEMINI=true` so dev runs don't pollute the table.

Training-pair export joins this table with `suggestion_feedback`:

```sql
-- score_commitment: 1:1 join via commitmentId
SELECT mi.promptText, mi.responseText, sf.editDiff, sf.reasonCategory
FROM   model_invocations mi
JOIN   suggestion_feedback sf ON sf.commitmentId = mi.commitmentId
WHERE  mi.callSite = 'score_commitment' AND sf.editDiff IS NOT NULL;
```

See `backend/app/models.py` (`ModelInvocation`) and the migration at `backend/alembic/versions/20260503_add_model_invocations.py`.

---

## Architecture at a glance

```
EXTENSION (Gmail sidebar)          WEB APP (/dashboard/feedback)
        │                                     │
        │ dismiss / edit / false-neg          │ filter, aggregate, drill down
        ▼                                     ▼
┌─────────────────────────────────────────────────────────────────┐
│  FastAPI backend                                                │
│    /api/suggestions/*/dismiss      → writes dismiss feedback   │
│    /api/suggestions/*/accept       → diff overrides → edit    │
│    /api/feedback/false-negative    → writes false-neg feedback│
│    /api/feedback/dashboard         → team-wide list + filters │
│    /api/feedback/dashboard/stats   → aggregates               │
└─────────────────────────────────────────────────────────────────┘
        │
        ▼
    Postgres: suggestion_feedback
    (+ CommitmentEventLog.human_action entries referencing feedback id)
```

Key files:

- `backend/app/models.py` — `SuggestionFeedback`, enums
- `backend/app/routes/suggestions.py` — dismiss + accept feedback capture
- `backend/app/routes/feedback.py` — false-neg + dashboard endpoints
- `backend/app/feedback_helpers.py` — diff, snapshot, stage mapping
- `chrome-extension/src/sidebar/DismissReasonDialog.tsx` + `FalseNegativeDialog.tsx`
- `src/pages/FeedbackDashboard.tsx` + `src/components/feedback/FeedbackDetailPanel.tsx`

---

## How we'll use this to improve detection

Feedback collection is only step one. The whole pipeline:

```
Phase 1 — CAPTURE        [DONE]  Instrument dismiss/edit/false-neg
Phase 2 — ACCUMULATE     [NOW]   Let the team use Togi; watch the dashboard
Phase 3 — LABEL           ↑      Build a gold-labeled eval set from feedback
Phase 4 — HARNESS         ↑      Script to run prompt against eval set → P/R/F1
Phase 5 — ITERATE         ↑      Hand-edit prompts w/ harness as regression gate
Phase 6 — PERSONALIZE     ↑      Inject per-user few-shots into detection prompt
Phase 7 — OPTIMIZE       ?      DSPy or fine-tuning — only if 5/6 plateau
```

### Phase 3: Eval set

Once we have ~200–300 feedback rows that humans have sanity-checked, we convert them into labeled input→output pairs:

- **Input**: the raw email (subject, body, from, context snapshot)
- **Expected output**: the correct `{commitments: [...], kill_filter: bool}` for that email

Half of those labels come from the `dismiss` / `false_negative` rows (the user told us the AI was wrong). The other half should be **positives** where the AI was correct and the user accepted without editing — otherwise the eval set is skewed toward errors.

Who labels: one person, reviewed async by another. Script exports candidates → human verifies → import back. Store in a new `eval_example` table.

### Phase 4: Eval harness

CLI script: `python -m tests.eval.harness --prompt-version=current`.

Runs the detection pipeline on every eval example, compares to expected. Reports per-stage metrics:

- Kill filter: precision / recall on the kill decision
- Detection: F1 per commitment type, matched by (owner, description similarity)
- Priority scoring: MAE + rank correlation vs expected priority

Baselines stored in `backend/tests/eval/baselines/<date>.json`. CI-friendly: non-zero exit if F1 drops > 5% vs baseline.

### Phase 5: Prompt iteration

Boring, effective. Branch → edit `COMMITMENT_DETECTION_PROMPT` in `commitment_detector.py` → run harness → compare to baseline → PR review w/ diff report attached. ~80% of wins come from this phase. No magic required.

### Phase 6: Per-user few-shots

Once a user has ≥20 feedback rows, inject their top-3 recent dismissals/edits as few-shot examples in the detection prompt:

> "User previously marked the following as incorrect: ..."

Gives Togi a cheap form of personalization without retraining. Toggleable via env var, validated against the harness before rollout.

### Phase 7 (maybe): DSPy or fine-tuning

Read this section with skepticism — these are later-stage options, not starting points.

#### On DSPy specifically

DSPy is Stanford's framework for **programmatic prompt optimization**. You express your prompt as typed modules with input/output signatures, provide an eval set and a metric, and it iteratively optimizes the prompt (or few-shot examples, or even the reasoning structure) against your metric. Optimizers include `BootstrapFewShot`, `MIPRO`, `COPRO`.

**Where it could help us:** once we have a solid eval harness and a stable metric, DSPy can do in hours what manual iteration takes weeks for — search over prompt variants and few-shot selections to maximize F1.

**Where it won't:**
- Without an eval set, DSPy has nothing to optimize against.
- Without a clear, computable metric, it's guessing just like us.
- It requires rewriting the detection prompt as DSPy modules — non-trivial refactor.

**Honest recommendation:** **don't adopt DSPy yet.** The ROI story for DSPy is "manual iteration has plateaued and we still need gains." We're at "we haven't captured any feedback yet." Skipping to DSPy now is cargo-culting. Revisit when Phase 5 has delivered 3+ months of iteration and metrics are flatlining.

If and when we do try it, the path is:
1. Keep the existing prompt as a baseline.
2. Re-express detection as a DSPy module with the same input/output shape.
3. Run a `BootstrapFewShot` optimizer against our eval set (same one used by the harness).
4. Compare DSPy-optimized prompt vs hand-tuned baseline on held-out test set.
5. Ship whichever wins by ≥5% F1.

#### On fine-tuning (Gemini via Vertex AI)

Reserved for when **all** of these are true:

- Eval harness exists and is trusted
- Prompt + few-shots has plateaued (< 2% F1 gain over two months)
- ≥ 500 `model_invocations` rows with non-null `suggestion_feedback.editDiff` (the gold corrections); ~1000 silver (accepted-as-is invocations as positives)
- Inference cost or latency is an actual bottleneck

Training pairs come from the `model_invocations × suggestion_feedback` join shown above — the prompt and response are already captured, the correction is the `editDiff`. Without this capture in place there is no fine-tune; with it, Phase 7 becomes a sampling + labeling problem rather than an instrumentation one.

Most teams get here and discover prompt + few-shots was 90% of the answer. Fine-tuning probably isn't where we'll spend the effort.

---

## Compare across models (in the dashboard)

Once a feedback row has captured prompt + response, the detail panel offers a **"Compare across models"** control: pick an alternate Gemini variant (Flash vs Pro vs prior versions) from the dropdown, click *Re-run prompt*, and the same prompt is sent verbatim against the alternate model. The output is parsed and rendered as commitment cards alongside the original — visual parity with the live dashboard, so non-technical readers can eyeball "is this a model bottleneck or a prompt bottleneck?" without needing the eval harness.

A few specifics worth knowing:

- **Verbatim replay.** We resend the *stored* prompt text, not a freshly-rendered one. So a replay reflects the prompt as it was at original-call time — useful for fine-tuning archaeology, not for testing whether your *new* prompt fixes the issue. For that, use the eval harness (Phase 4).
- **Cached.** A `(parent_invocation, model)` pair is replayed once and cached. Same model on same row → returns the cached result, not a fresh API call. Use `?force=true` to override.
- **Allowed models.** Configured via `ALLOWED_REPLAY_MODELS` in `backend/app/services/ai/gemini.py`. Edit the list to add new variants.
- **Cost.** Each *new* replay is a real API call. The cache plus the dropdown's small whitelist keep this contained, but at this point we have no per-user daily limit — abuse it and we'll add one.

The two collapsible sections below the replay control — *"Prompt sent to model"* and *"Raw model response"* — show the captured production text for the current row. Closed by default to keep the panel scannable.

---

## How you can help (the ask)

**When Togi gets it wrong in your Gmail**

1. Click dismiss → **pick a reason**. Even one click. Avoid always-Skip — a dismiss without a reason is a data point with no label.
2. If the reason is genuinely novel, type a sentence in the textarea. Five words is plenty. Don't overthink it.
3. If Togi missed something on an email, click **Togi missed a commitment here** in the empty-state sidebar. This is our only signal for misses — without it, the model gets no feedback on what it should have caught.

**When you edit before accepting**

Just edit normally. The diff is captured automatically. No extra action required.

**Weekly**

Open `/dashboard/feedback`, filter by "Last 7d", skim the list. If you see a pattern (e.g., Togi keeps flagging newsletters as commitments), **tell us in Slack** — that's the kind of signal that shortcuts weeks of solo data-staring.

---

## Known limitations

- **Dashboard is visible to every logged-in user.** No role check. `reasonText` fields you type are visible to teammates. Keep that in mind — don't type anything you wouldn't say aloud.
- **Re-detect runs async** via FastAPI `BackgroundTasks` (same process). If the API container restarts mid-scan, in-flight re-detects are lost. Acceptable for now; migrate to Celery if it becomes a real problem.
- **False-neg feedback is linked to `emailProcessedId` via `ON DELETE CASCADE`.** If that email gets re-detected (which deletes + recreates the `EmailProcessed` row), attached false-neg feedback is wiped. The `originalSuggestion` JSONB snapshot isn't relevant here since there was no original suggestion — the row itself is the loss. Fix is a migration to `ON DELETE SET NULL`; tracked as a separate cleanup.
- **Silent dismisses (Skip button) write rows with `reasonCategory = NULL`.** Useful as a denominator but not as a label. The more reasons we get, the faster the model improves.
- **No automatic labeling of `edit` feedback yet.** We capture the diff; we don't yet translate it into a structured "this is what the AI should have produced" target. Phase 3 labeling will do that.
- **`model_invocations` uses Postgres TEXT.** At current scan rates a full prompt+response is ~7KB per processed email. ~50 MB/user/year. Comfortably within Postgres until we cross ~10 GB total — at the 5 GB mark, plan migration of cold rows to GCS. The detection prompt is the **first** Postgres surface holding raw email body content (the existing `emails_processed` table stores only headers); user-deletion cascades cover the obvious case but anything broader (per-row redaction, retention windows) hasn't been built.
- **Replay rate-limit.** No per-user daily cap on the "Re-run prompt" button today. The cache + small model whitelist make abuse difficult-by-design but possible. Add `app/ratelimit.py` enforcement if it becomes real.

---

## Quick reference: key paths

| Concern                  | File                                                           |
| ------------------------ | -------------------------------------------------------------- |
| DB schema                | `backend/app/models.py` → `SuggestionFeedback`                 |
| Dismiss / edit capture   | `backend/app/routes/suggestions.py`                            |
| False-neg + dashboard    | `backend/app/routes/feedback.py`                               |
| Helpers (diff, snapshot) | `backend/app/feedback_helpers.py`                              |
| Migration                | `backend/alembic/versions/20260422_add_suggestion_feedback.py` |
| Extension dismiss UI     | `chrome-extension/src/sidebar/DismissReasonDialog.tsx`         |
| Extension miss UI        | `chrome-extension/src/sidebar/FalseNegativeDialog.tsx`         |
| Dashboard page           | `src/pages/FeedbackDashboard.tsx`                              |
| Dashboard row detail     | `src/components/feedback/FeedbackDetailPanel.tsx`              |
| Review-missed page       | `src/pages/ReviewMissed.tsx`                                   |
| Model invocation capture | `backend/app/services/ai/invocation_capture.py`                |
| ModelInvocation model    | `backend/app/models.py` → `ModelInvocation`                    |
| Replay endpoints         | `backend/app/routes/feedback.py` (`/replay/models`, `POST/GET /{id}/replay(s)`) |
| Allowed replay models    | `backend/app/services/ai/gemini.py` → `ALLOWED_REPLAY_MODELS`  |

---

## TL;DR

We instrumented Togi so every dismiss / edit / missed commitment writes a structured row the team can inspect on a dashboard. That data will feed an eval set → harness → manual prompt iteration, which is where 80% of the quality wins live. DSPy and fine-tuning are later-phase options, not starting points. The single thing that matters most right now: **when you dismiss, pick a reason.**
