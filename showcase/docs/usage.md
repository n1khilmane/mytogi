# Usage: what production taught us

Two pilot users from the founding team used Togi every day, from April to November 2026, on their real sales inboxes. Every number below is an aggregate pulled from the production database in a read-only session. Raw figures are in [stats.json](stats.json).

## Volume

| | User A | User B |
|---|---|---|
| Commitments detected | 1,791 | 1,807 |
| Accepted by the user | 124 | 210 |
| Completed | 328 | 210 |
| Auto-closed from email (no click) | 92 | 38 |
| Emails processed (inbox + sent) | 3,799 | 4,258 |
| Meetings processed | 712 | 1,137 |
| Feedback events filed | 299 | 274 |
| Days with detections | 156 | 127 |

Across all accounts: 3,711 commitments in total. 2,259 were things others owed the user and 1,452 were things the user owed others.

## What the numbers say

**Precision was the problem, not recall.** About 81% of detected commitments were dismissed. That matches our offline eval, where precision was about 0.5. It set our agenda: most of the later engineering went into *removing* cards, through the kill filter, the WOO gates, meeting-attendance suppression and thread dedup. Even so, both users kept triaging on most days for seven months.

**Closing loops automatically worked.** Of about 566 completed commitments, about 320 (57%) were closed from email evidence with no click. Of those, 141 were matched to the user's own sent reply, 115 to an inbound reply, and 64 were closed by the counterparty evaluator. The rest were closed by the user, either directly or by completing a linked task.

**Feedback made the product better.** Pilot users filed 573 feedback events: dismiss reasons, confirmations, edits and 82 "Togi missed this" reports. Every one became a triage ticket with a 96-hour SLA, and the same events fed the eval labels.

**The kill filter paid for itself.** Of the emails that got a kill-filter verdict, 31% were dropped by deterministic rules before any LLM call.

## LLM footprint

| Call site | Calls | Avg latency | Success |
|---|---|---|---|
| Detect commitments | 6,941 | 2.1 s | 95.5% |
| Score priority (retired in July) | 3,353 | 1.0–3.1 s | 97% |
| Detect completion | 1,436 | 0.9 s | 96.2% |
| Counterparty evaluator (3 gates) | 2,488 | 0.9–1.4 s | 95–97.5% |
| Architecture classifier | 1,142 | 0.9 s | 99.9% |

That adds up to 15,360 Gemini calls, about 51M prompt tokens and 2.4M response tokens. The prompt-to-response ratio of roughly 20:1 shows where the cost was: context such as the email thread, identity and org chart, not the output. LLM priority scoring cost one call per card, and we retired it in July.
