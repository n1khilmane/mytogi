# Specs

One folder per part of Togi. Each folder holds everything about that part: the spec, the decisions behind it and its diagrams. Change them as the product changes.

## Parts

| Part | Status | Owner | Last updated |
| --- | --- | --- | --- |
| [Feedback tracker](feedback-tracker/) | In review | Nikhil | 2026-10-20 |
| [Security release readiness](security-release/) | Approved | Nikhil | 2026-11-01 |
| [Analytics](analytics/) | In review | Nikhil | 2026-11-07 |
| [Monitoring](monitoring/) | In review | Nikhil | 2026-11-21 |

Detection, prioritization, the data model and WOO are still summarized in [`../context/`](../context/), with diagrams in [`../architecture/`](../architecture/). They move into their own folders here in later PRs.

## Folder layout

```
docs/specs/<part>/
├── README.md        # one-screen overview: status, links, open questions count
├── spec.md          # how it works now (living, edited as the product changes)
├── decisions/       # why: one numbered file per decision, never rewritten
│   └── 001-short-title.md
└── diagrams/        # Mermaid (.md) or draw.io files
```

Start a new part by copying [`_template/`](_template/).

## How a spec moves

1. **Draft** in Claude Docs, so Jordan, Maya and the team can comment inline.
2. **In review**: a copy lands here in a PR. While the status is "In review", the Claude Docs version is the master; refresh `spec.md` if it changes.
3. **Approved**: from now on the repo copy is the master. Change it through PRs. Keep the Claude Docs link in the header for history only.
4. **Retired**: the part is gone or replaced. Keep the folder, set the status, and link to what replaced it.

When a review produces decisions, write one decision file per decision.

## Decisions

- **Never rewrite an accepted decision.** If we change our minds, add a new file and set the old one's status to `Superseded by NNN`. Fixing typos is fine.
- One decision per file, numbered within the part: `001-short-title.md`, `002-…`.
- Each decision says what we chose, why, what else we considered and what it costs.
- Statuses: `Proposed`, `Accepted`, `Superseded by NNN`, `Rejected`.

Why keep decisions apart from the spec: a spec gets edited as things change, and the reasons get edited away with it. Six months from now, the decision files still say why the New limit is 2 days.

## Writing

- Lead with the summary. Plain words, short sections, tables for anything with columns.
- Keep "Open questions" at the bottom of `spec.md`. Delete each one once it's answered, and record the answer as a decision if it matters.
- When code changes behaviour a spec describes, update the spec in the same PR.
