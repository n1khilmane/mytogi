# Retrospective

<!-- TODO(both): sections below are pre-filled with what the record shows. Rewrite in your own voice; add the "why we stopped" section. -->

## Why we stopped
<!-- TODO: business reason (market, founders' direction, funding, time). One honest paragraph. -->

## What worked
- **Shipping inside Gmail.** The sidebar put each card next to the email it came from. Both pilot users triaged on most days for seven months.
- **Evals before deploys.** Treating prompts as versioned code with blocking evals let two people change an LLM pipeline 10 times in production without regressions they couldn't see.
- **Confidence routing everywhere.** Auto-act with undo, confirm, or stay silent. About 57% of completions closed themselves from email evidence.
- **Hide, never delete.** Every gate decision could be recovered and audited, which made aggressive filtering safe to try.
- **One small box.** A single droplet, a golden snapshot and written runbooks were enough. Load testing showed the bottleneck was our code, not the hardware.
- **Written decisions.** Short decision records and rollout plans meant we rarely argued about the same thing twice.

## What didn't
- **Precision never reached its target.** Offline precision stayed around 0.5 against a goal of 0.8, and about 81% of cards were dismissed. Much of our later effort went into removing bad cards rather than building new value.
- **Two users is a thin signal.** Our eval labels came from the same two inboxes we tuned on. The architecture classifier's 11-case eval had the same weakness.
- **Unmerged security work.** Token encryption and revocable sessions sat on branches while production ran without them. We fixed that, but only after an audit forced it.
- **Target state versus shipped state.** The architecture diagrams describe Slack, Salesforce, Meet transcripts and an agent execution layer. None of them shipped. We could have scoped harder.

## What we'd do differently
<!-- TODO: 3 bullets each. -->
