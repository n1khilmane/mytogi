"""Auto-composition for counterparty (waiting-on-others) commitments.

User commitments compose into ONE overarching commitment with `atomicRecord` subtasks
(composition_layer.py). Counterparty atomics historically bypassed composition, so a
single email spawned many granular "waiting on X" cards. This module runs AFTER detection
has persisted the individual counterparty rows and collapses them per (message, counterparty)
into ONE composed row — mirroring the manual `POST /merge-waiting-on`, but automatic.

Design note: this runs POST-persist (not inside the detect loops) on purpose — the per-atomic
WOO Responsibility Gate (Gate B) and confidence filters run first during detection, so this
only ever composes the WOOs that already survived those gates. Reuses the same
`synthesize_description(framing="counterparty")` + `atomicRecord` shape as the manual merge.
Idempotent: already-composed rows are excluded, so re-running an email is a no-op.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

import structlog
from sqlalchemy.orm import Session

from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CompositionOrigin,
    OutputClass,
    RelevanceTier,
    Task,
)

logger = structlog.get_logger()


def _row_to_record(c: Commitment) -> Dict:
    """Serialize a counterparty Commitment row into an atomicRecord subtask entry.
    Same shape as composition_layer._atomic_to_record so POST /{id}/split can restore."""
    deadline = None
    if isinstance(c.deadlines, dict):
        deadline = c.deadlines.get("explicit_deadline")
    return {
        "type": c.type.value if c.type else "received",
        "direction": c.direction.value if c.direction else "received",
        "explicit_or_implicit": c.explicitOrImplicit.value if c.explicitOrImplicit else "explicit",
        "description": c.description,
        "source_text": c.sourceText,
        "title": c.title,
        "estimated_minutes": c.estimatedMinutes,
        "flags": list(c.flags or []),
        "confidence": dict(c.confidence or {}),
        "output_class": c.outputClass.value if c.outputClass else OutputClass.counterparty_commitment.value,
        "counterparty_name": c.counterpartyName,
        "counterparty_email_or_domain": c.counterpartyEmailOrDomain,
        "context_label": None,
        "action_deadline_iso": deadline,
        "composed_source_commitment_id": str(c.id),
    }


def _compose_group(db: Session, user_id, group: List[Commitment]) -> None:
    """Collapse >=2 same-counterparty WOO rows into the earliest (keeper): synthesize a
    'waiting on {X} to …' line, store the constituents as atomicRecord subtasks, and dismiss
    the rest (+ delete any stranded Tasks). Caller commits."""
    now = datetime.now(timezone.utc)
    ordered = sorted(group, key=lambda c: (c.createdAt or now, str(c.id)))
    keeper = ordered[0]
    others = ordered[1:]

    # Synthesize a single counterparty-framed line from all the sub-actions. Imported inline
    # (mirrors the manual-merge route) to keep this module's import light.
    from app.services.detection.commitment_detector import DetectedCommitment
    from app.services.detection.description_synthesizer import synthesize_description
    dc_atomics = [
        DetectedCommitment(
            type="received", direction="received", explicit_or_implicit="explicit",
            description=c.description or "", source_text=c.sourceText or "", title=c.title or "",
            confidence=dict(c.confidence or {}),
        ) for c in ordered
    ]
    cp_name = next((c.counterpartyName for c in ordered if c.counterpartyName), None) or "them"
    desc_result = synthesize_description(
        db=db, user_id=user_id, atomics=dc_atomics,
        counterparty_name=cp_name, composed_type="received", framing="counterparty",
    )
    # Fall back to a joined description when the LLM punts to its generic template.
    seen: List[str] = []
    for c in ordered:
        d = (c.description or "").strip()
        if d and d not in seen:
            seen.append(d)
    join_description = "; ".join(seen)[:300] or (keeper.description or "")
    merged_description = desc_result.description if desc_result.source != "fallback" else join_description

    # Promote the keeper into the composed master.
    keeper.description = merged_description
    keeper.title = merged_description[:80]
    joined_src = "\n---\n".join(c.sourceText or "" for c in ordered if c.sourceText)
    if joined_src:
        keeper.sourceText = joined_src
    keeper.compositionOrigin = CompositionOrigin.composed
    keeper.atomicRecord = [_row_to_record(c) for c in ordered]
    keeper.estimatedMinutes = min(60, sum(int(c.estimatedMinutes or 15) for c in ordered) or 15)
    meta = dict(keeper.compositionMetadata or {})
    meta.update({
        "rule_match_signature": {"decision": "auto_compose_counterparty"},
        "atomic_count": len(ordered),
        "original_description": merged_description,
        "llm_description_model": desc_result.model_name,
        "llm_description_source": desc_result.source,
        "composed_source_commitment_ids": [str(c.id) for c in others],
    })
    keeper.compositionMetadata = meta

    # Dismiss the folded rows + delete any stranded Tasks (none at pure detection time,
    # but be safe if a row was already accepted).
    other_ids = [c.id for c in others]
    if other_ids:
        for t in db.query(Task).filter(Task.userId == user_id, Task.commitmentId.in_(other_ids)).all():
            db.delete(t)
    for c in others:
        c.status = CommitmentStatus.dismissed
        c.dismissedAt = now
        c.expiryReason = "composed"

    db.add(CommitmentEventLog(
        commitmentId=keeper.id,
        contextId=keeper.primaryContextId,
        userId=user_id,
        eventType=CommitmentEventType.composition_manual_merge,
        actor="system",
        payload={
            "kind": "counterparty",
            "trigger": "auto_compose_counterparty",
            "kept_commitment_id": str(keeper.id),
            "atomic_count": len(ordered),
            "source_commitment_ids": [str(c.id) for c in others],
            "counterparty": cp_name,
        },
    ))


def compose_counterparty_for_message(db: Session, user_id, source_id: Optional[str]) -> int:
    """Collapse the granular WOO rows a single message produced into ONE per counterparty.

    Groups the open, visible counterparty commitments from `source_id` by counterparty and
    composes each group of >=2. Returns the number of groups composed. Idempotent + best-effort;
    the caller owns the commit."""
    if not source_id:
        return 0

    # Session runs with autoflush=False (database.py) — the counterparty rows this very
    # request just added are otherwise invisible to the query below, silently composing 0.
    db.flush()

    rows = db.query(Commitment).filter(
        Commitment.userId == user_id,
        Commitment.sourceId == source_id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.dismissedAt.is_(None),
        # Only compose the VISIBLE tiers — Gate-B-suppressed / low-relevance rows stay out.
        Commitment.relevanceTier.in_([RelevanceTier.high.value, RelevanceTier.medium_active.value]),
        # Never re-compose an existing master.
        Commitment.compositionOrigin != CompositionOrigin.composed,
    ).all()

    # Group by counterparty key (email/domain else name). No-counterparty rows are left alone.
    groups: Dict[str, List[Commitment]] = {}
    for r in rows:
        key = ((r.counterpartyEmailOrDomain or r.counterpartyName) or "").strip().lower()
        if not key:
            continue
        groups.setdefault(key, []).append(r)

    composed = 0
    for key, group in groups.items():
        if len(group) < 2:
            continue
        _compose_group(db, user_id, group)
        composed += 1

    if composed:
        logger.info("counterparty_auto_composed", source_id=source_id, groups=composed, rows=len(rows))
    return composed
