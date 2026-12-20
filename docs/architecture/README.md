# Togi — Target-State Architecture Diagrams

Editable draw.io files (open with [draw.io desktop](https://get.diagrams.net/) or [app.diagrams.net](https://app.diagrams.net)). These describe the **target-state** system from the master product doc (Togi.docx specs, Mar-Jul 2026) — NOT the legacy P0-P4 deal-snapshot pipeline described in the repo root ARCHITECTURE.md.

| # | File | Covers |
|---|------|--------|
| 01 | `01-system-overview.drawio` | Sources → Intelligence layer (Detect→Contextualize→Prioritize→Orchestrate→Monitor) → storage, surfaces, Kit, CRM write-back |
| 02 | `02-commitment-detection-pipeline.drawio` | Kill filter (L1 code) → Three-Gate LLM test (L2) → post-processing (L3), output classes, flags |
| 03 | `03-data-model.drawio` | Entities (Account, Context, Commitment, WOO record, Event Log, Person, Profile) + commitment state machine `new→active→awaiting→returned→done` (cardinal rule: one record, views are filters, metrics never reset) |
| 04 | `04-completion-detection.drawio` | 3 detection channels, confidence routing, undo/partial/edge cases, precision targets |
| 05 | `05-counterparty-woo-pipeline.drawio` | Responsibility gate (Jul 15), context-active determination, coverage gate, decay, review queue |
| 06 | `06-prioritization-engine.drawio` | Dual-question Penalty/Return scoring (55/45), render-time decay, overrides, learning; WOO Penalty/Trajectory variant; interim manual-ordering status |
| 07 | `07-context-assembly-kit.drawio` | Context assembly walk, briefing package, Kit triage, three-way routing, agent catalog, approval gate, monitoring |

Conventions: blue = source systems · green = deterministic Togi services · purple = LLM steps · yellow = decision/gate/storage · orange = user surfaces · red = Kit/agents.
