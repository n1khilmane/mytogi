# 001. Retention windows for email-derived content

- **Status:** Proposed, pending founder discussion (reopened 2026-11-04)
- **Date:** 2026-11-01, reopened 2026-11-04
- **Decided by:** Nikhil
- **Affects:** [spec](../spec.md) SEC-6 (#115)

## Status note (2026-11-04)

Reopened before anything was purged. On 2026-11-04 the founders chose to **keep all history** until these windows are discussed. Anish's prod check (#150) showed what the first purge would remove: about 11.5k of 13.9k prompts (everything before about Oct 3), 1.6k of 1.6k meeting transcripts, and feedback replay for 323 `suggestion_feedback` rows. The golden-dataset harvest would then only see the last 30 days. The "agent chat: 30 days" line was never part of the original question and also waits for that discussion.

Until this decision is accepted again, `RETENTION_PURGE_ENABLED` defaults to `false` (SEC-6, #150). The windows below are the proposal under discussion, not a commitment. Do not quote them in the privacy policy or the CASA answers yet.

Open points for the discussion:
- The windows themselves, especially 30 days for prompts given feedback replay and eval data.
- Whether prompts linked to open feedback tickets are kept past the window.
- Agent chat window (server and the extension's local copy).
- Transcripts: 7 days on `meetings_processed`, but `promptText` holds transcript text for its own window. Which one is the promise?
- Run the golden-dataset harvest and take an encrypted backup before the first purge.

## Context

SEC-6 needs a default window for each kind of stored email content. The spec proposed values, but nobody had confirmed them.

## Decision

- `model_invocations.promptText` and `responseText`: set to null after 30 days; the metadata row is kept.
- `meetings_processed.transcript`: null after 7 days.
- Rejected or sent `followup_drafts`: deleted after 30 days.
- Agent chat messages: 30 days.

Each window is a config value, not a constant.

## Why

These windows are short enough to limit what a leak exposes and to answer the CASA questionnaire, and long enough for feedback replay during the pilot.

## Alternatives considered

- **Keep everything:** this is today's behaviour. It fails Google's user-data policy and enterprise reviews.
- **Shorter windows (7 days everywhere):** this would cut off prompt replay for feedback triage.

## Consequences

The `purge_expired_content` beat task and the privacy policy both use these values. Prompt capture for training or replay becomes opt-in per user (SEC-6 item 2).
