# Retention and prompt capture (SEC-6)

Windows from [decision 001](decisions/001-retention-windows.md). Each is a config value in `backend/app/config.py`.

| Content | Window | Action | Config |
|---|---|---|---|
| `model_invocations.promptText` / `responseText` | 30 days | set NULL, row kept | `RETENTION_PROMPT_DAYS` |
| `meetings_processed.transcript` | 7 days | set NULL, row kept | `RETENTION_TRANSCRIPT_DAYS` |
| `followup_drafts` with status `rejected` or `sent` | 30 days since `updatedAt` | delete | `RETENTION_FOLLOWUP_DRAFT_DAYS` |
| `agent_chat_messages` (+ `agent_actions`, sessions left empty) | 30 days | delete | `RETENTION_AGENT_CHAT_DAYS` |
| Extension `chrome.storage.local` chat history | 30 days | removed by the service worker on start/install | `CHAT_RETENTION_MS` in `chrome-extension/src/lib/storage.ts` |

- Task: `app.jobs.tasks.purge_expired_content`, beat entry `purge-expired-content`, daily. Code: `backend/app/services/retention.py`. Work runs in batches of `RETENTION_BATCH_SIZE` (500) rows, one commit per batch.
- **Off by default** (`RETENTION_PURGE_ENABLED=false`). On 2026-11-04 the founders chose to keep the history until the windows are decided; decision 001 is pending discussion. The first run deletes historical content irreversibly: on prod about 11.5k of 13.9k prompts and 1.6k of 1.6k transcripts, plus replay for 323 `suggestion_feedback` rows. Before setting it `true`: run the golden-dataset harvest, take an encrypted SEC-3 backup, and decide whether prompts linked to open feedback tickets are kept.

## Prompt capture is opt-in

`users.promptCaptureOptIn` (default false). `write_invocation_row` stores prompt/response text only when it is true; otherwise the `model_invocations` row keeps metadata (call site, model, latency, tokens) with NULL text. The migration set it true for every existing user (all internal, decision 002). Users change it with `PATCH /api/auth/me {"promptCaptureOptIn": true|false}`.

Feedback replay (`routes/feedback.py` `_find_parent_invocation`) ignores invocations without `promptText`, so a replay returns 404 for opted-out users and for rows past the window.

## Internal access (SEC-11)

The feedback dashboard, stats, user list, replay and attachments show only users on `FEEDBACK_TEAM_USER_IDS` or with `promptCaptureOptIn = true`; others return 404 / are omitted. List rows mask emails (`j***@acme.com`) and drop bodies, captured suggestions and edit values. `GET /api/feedback/dashboard/{id}`, `POST /{id}/replay`, `GET /{id}/replays`, `POST /{id}/replay-orgchart` and attachment downloads write an `access_log` row (`actorUserId`, `subjectUserId`, `endpoint`, `resourceType`, `resourceId`, `createdAt`). `access_log` has no foreign keys so it survives account deletion.
