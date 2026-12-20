# Feedback workflow

Seven statuses. Clear fixes run straight through; anything unclear stops at Discuss. Any status can move to any other; arrows show the normal paths. Edit here and copy into [`../spec.md`](../spec.md).

```mermaid
flowchart LR
    New -->|clear fix| InProgress[In Progress]
    InProgress --> Verifying --> Done
    InProgress -->|developer is certain| Done
    New -->|needs a decision| Discuss
    InProgress <-->|decided within 3 working days| Discuss
    Discuss --> LongTerm[Long Term]
    Discuss -->|won't fix| Archived
    LongTerm -->|review date or trigger| InProgress
    LongTerm --> Archived
```
