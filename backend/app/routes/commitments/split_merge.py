"""Split, merge, merge-waiting-on."""


import uuid as uuid_mod
from datetime import datetime, timezone
from typing import Any, Dict, List
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    CompositionOrigin,
    OutputClass,
    Task,
    TaskStatus,
    User,
)
from app.realtime import emit_to_user

# Event names
from app.routes.commitments._shared import (
    COMMITMENT_DETECTED,
    COMMITMENT_STATUS_CHANGED,
    _plan_waiting_on_merge,
)
from app.schemas import (
    CommitmentResponse,
)

logger = structlog.get_logger()


router = APIRouter()


@router.post("/{commitment_id}/split", response_model=List[CommitmentResponse])
async def split_commitment(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Split a composed commitment back into its constituent atomics.

    Recreates one row per entry in atomic_record with composition_origin =
    single_atomic. The source row is marked dismissed with expiryReason =
    'superseded_by_split' so history queries can still surface it.
    """
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")

    if commitment.compositionOrigin not in (CompositionOrigin.composed, CompositionOrigin.manual_merge):
        raise HTTPException(
            status_code=400,
            detail="Only composed or manually-merged commitments can be split.",
        )

    atomic_record = commitment.atomicRecord or []
    if not atomic_record:
        raise HTTPException(
            status_code=400,
            detail="atomic_record is empty; cannot split.",
        )

    from app.models import CommitmentDirection, CommitmentExplicitness, CommitmentType, RelevanceTier

    recreated: List[Commitment] = []
    for entry in atomic_record:
        try:
            ctype = CommitmentType(entry.get("type", "standard"))
        except (ValueError, TypeError):
            ctype = CommitmentType.standard
        try:
            direction = CommitmentDirection(entry.get("direction", "made"))
        except (ValueError, TypeError):
            direction = CommitmentDirection.made
        try:
            explicit = CommitmentExplicitness(entry.get("explicit_or_implicit", "explicit"))
        except (ValueError, TypeError):
            explicit = CommitmentExplicitness.explicit
        # Preserve the constituent's output class — a composed/merged *counterparty* row must
        # split back into counterparty rows, not degrade to user commitments (old hardcode).
        try:
            entry_oclass = OutputClass(entry.get("output_class", "user_commitment"))
        except (ValueError, TypeError):
            entry_oclass = OutputClass.user_commitment

        new_row = Commitment(
            id=uuid_mod.uuid4(),
            userId=current_user.id,
            primaryContextId=commitment.primaryContextId,
            type=ctype,
            direction=direction,
            explicitOrImplicit=explicit,
            description=entry.get("description") or "",
            sourceText=entry.get("source_text") or "",
            flags=entry.get("flags") or None,
            confidence=entry.get("confidence") or None,
            status=CommitmentStatus.detected,
            sourceType=commitment.sourceType,
            sourceId=commitment.sourceId,
            title=entry.get("title") or (entry.get("description") or "")[:80],
            estimatedMinutes=entry.get("estimated_minutes") or 15,
            sourceRef=commitment.sourceRef,
            sourceThreadId=commitment.sourceThreadId,
            sourceSender=commitment.sourceSender,
            dealId=commitment.dealId,
            outputClass=entry_oclass,
            compositionOrigin=CompositionOrigin.single_atomic,
            relevanceTier=RelevanceTier.high.value,  # freshly split rows stay visible
            counterpartyName=entry.get("counterparty_name") or commitment.counterpartyName,
            counterpartyEmailOrDomain=entry.get("counterparty_email_or_domain") or commitment.counterpartyEmailOrDomain,
            counterpartyKind=commitment.counterpartyKind,
        )
        db.add(new_row)
        db.flush()
        recreated.append(new_row)

        # Per-row detected event so each new row has a clean event-log trail.
        db.add(CommitmentEventLog(
            id=uuid_mod.uuid4(),
            commitmentId=new_row.id,
            userId=current_user.id,
            eventType=CommitmentEventType.detected,
            actor=current_user.email,
            payload={
                "source_id": commitment.sourceId,
                "type": entry.get("type"),
                "split_from_commitment_id": str(commitment.id),
            },
        ))

    # Supersede the original.
    commitment.status = CommitmentStatus.dismissed
    commitment.dismissedAt = datetime.now(timezone.utc)
    commitment.expiryReason = "superseded_by_split"

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        userId=current_user.id,
        eventType=CommitmentEventType.composition_split,
        actor=current_user.email,
        payload={
            "atomic_count": len(atomic_record),
            "recreated_commitment_ids": [str(r.id) for r in recreated],
        },
    ))

    db.commit()
    for r in recreated:
        db.refresh(r)

    try:
        await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
            "id": str(commitment.id),
            "status": "dismissed",
            "expiryReason": "superseded_by_split",
            "recreated_ids": [str(r.id) for r in recreated],
        })
    except Exception:
        pass

    return [CommitmentResponse.model_validate(r) for r in recreated]


@router.post("/merge", response_model=CommitmentResponse)
async def merge_commitments(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Manually merge two or more standalone commitments from the same source.

    Required body: {"commitment_ids": ["<uuid>", "<uuid>", ...]}.

    Enforces R1 (all share sourceThreadId — same email thread) and R2 (all share
    counterpartyEmailOrDomain).
    R3, R4, and the anti-composition override may be violated — those are
    captured in the composition_manual_merge event payload for telemetry.
    """
    commitment_ids = payload.get("commitment_ids") or []
    if not isinstance(commitment_ids, list) or len(commitment_ids) < 2:
        raise HTTPException(status_code=400, detail="Provide at least two commitment_ids to merge.")
    try:
        ids = [UUID(x) for x in commitment_ids]
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid commitment_id format.")

    commitments = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.id.in_(ids),
    ).all()
    if len(commitments) != len(ids):
        raise HTTPException(status_code=404, detail="One or more commitments not found.")

    # R1 — same thread (relaxed from same source message): items from different
    # emails in the SAME thread can be merged, since they're often the same
    # real-world task split across replies (item 8b). Cross-thread merges stay blocked.
    thread_ids = {c.sourceThreadId for c in commitments}
    if len(thread_ids) > 1 or None in thread_ids:
        raise HTTPException(
            status_code=400,
            detail="Merge requires all commitments to share the same email thread (R1).",
        )

    # R2 — same counterparty.
    counterparty_keys = {(c.counterpartyEmailOrDomain or "").lower() for c in commitments}
    if len(counterparty_keys) > 1:
        raise HTTPException(
            status_code=400,
            detail="Merge requires all commitments to share the same counterparty (R2).",
        )

    # The composed row is a user_commitment — only merge user commitments (WOO items
    # group by display, not destructive merge).
    if any(c.outputClass != OutputClass.user_commitment for c in commitments):
        raise HTTPException(
            status_code=400,
            detail="Only your own commitments can be merged.",
        )

    # Diagnostic — capture which downstream rules WOULD have failed so we keep
    # learning where users disagree with the auto-rule engine.
    deadlines = [c.deadlines.get("explicit_deadline") if c.deadlines else None for c in commitments]
    deadlines = [d for d in deadlines if d]
    rules_violated: List[str] = []
    # Cheap R4 hint: if any 2 deadlines are > 7 days apart, R4 was violated.
    if len(deadlines) >= 2:
        try:
            from datetime import datetime as _dt
            parsed = sorted(_dt.fromisoformat(d).date() for d in deadlines)
            if (parsed[-1] - parsed[0]).days > 7:
                rules_violated.append("R4")
        except Exception:
            pass

    # Re-synthesize the description. Hits the cache on identical inputs.
    from app.services.detection.commitment_detector import DetectedCommitment
    from app.services.detection.description_synthesizer import synthesize_description

    cp_name = next((c.counterpartyName for c in commitments if c.counterpartyName), None) or "team"
    composed_type_str = "standard"
    # Reconstruct DetectedCommitment-like shape from each commitment row.
    dc_atomics = [
        DetectedCommitment(
            type=c.type.value if c.type else "standard",
            direction=c.direction.value if c.direction else "made",
            explicit_or_implicit=(c.explicitOrImplicit.value if c.explicitOrImplicit else "explicit"),
            description=c.description or "",
            source_text=c.sourceText or "",
            title=c.title or "",
            estimated_minutes=c.estimatedMinutes or 15,
            flags=list(c.flags or []),
            confidence=dict(c.confidence or {}),
        ) for c in commitments
    ]
    desc_result = synthesize_description(
        db=db,
        user_id=current_user.id,
        atomics=dc_atomics,
        counterparty_name=cp_name,
        composed_type=composed_type_str,
    )

    # Build the merged commitment row.
    primary = commitments[0]
    atomic_record = []
    for c in commitments:
        atomic_record.append({
            "type": c.type.value if c.type else "standard",
            "direction": c.direction.value if c.direction else "made",
            "explicit_or_implicit": c.explicitOrImplicit.value if c.explicitOrImplicit else "explicit",
            "description": c.description,
            "source_text": c.sourceText,
            "title": c.title,
            "estimated_minutes": c.estimatedMinutes,
            "flags": list(c.flags or []),
            "confidence": dict(c.confidence or {}),
            "output_class": OutputClass.user_commitment.value,
            "counterparty_name": c.counterpartyName,
            "counterparty_email_or_domain": c.counterpartyEmailOrDomain,
            "manual_merge_source_commitment_id": str(c.id),
        })

    merged = Commitment(
        id=uuid_mod.uuid4(),
        userId=current_user.id,
        primaryContextId=primary.primaryContextId,
        type=primary.type,
        direction=primary.direction,
        explicitOrImplicit=primary.explicitOrImplicit,
        description=desc_result.description,
        sourceText="\n---\n".join(c.sourceText or "" for c in commitments if c.sourceText),
        flags=list({f for c in commitments for f in (c.flags or [])}) or None,
        confidence=primary.confidence,
        status=CommitmentStatus.detected,
        sourceType=primary.sourceType,
        sourceId=primary.sourceId,
        title=primary.title or desc_result.description[:80],
        estimatedMinutes=min(60, sum(c.estimatedMinutes or 15 for c in commitments)),
        sourceRef=primary.sourceRef,
        sourceThreadId=primary.sourceThreadId,
        sourceSender=primary.sourceSender,
        dealId=primary.dealId,
        outputClass=OutputClass.user_commitment,
        compositionOrigin=CompositionOrigin.manual_merge,
        atomicRecord=atomic_record,
        compositionMetadata={
            "rule_match_signature": {"decision": "manual_merge", "rules_violated": rules_violated},
            "llm_description_model": desc_result.model_name,
            "llm_description_prompt_version": "compose_desc_v1",
            "atomic_count": len(commitments),
            "source_message_id": primary.sourceId,
            "description_source": desc_result.source,
            "original_description": desc_result.description,
        },
        counterpartyName=cp_name if cp_name != "team" else None,
        counterpartyEmailOrDomain=primary.counterpartyEmailOrDomain,
        counterpartyKind=primary.counterpartyKind,
    )
    db.add(merged)
    db.flush()

    # Supersede each input commitment.
    for c in commitments:
        c.status = CommitmentStatus.dismissed
        c.dismissedAt = datetime.now(timezone.utc)
        c.expiryReason = "merged"

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=merged.id,
        userId=current_user.id,
        eventType=CommitmentEventType.composition_manual_merge,
        actor=current_user.email,
        payload={
            "source_commitment_ids": [str(c.id) for c in commitments],
            "atomic_count": len(commitments),
            "rules_violated": rules_violated,
            "description_source": desc_result.source,
        },
    ))
    if desc_result.source == "fallback":
        db.add(CommitmentEventLog(
            id=uuid_mod.uuid4(),
            commitmentId=merged.id,
            userId=current_user.id,
            eventType=CommitmentEventType.composition_description_fallback,
            actor=current_user.email,
            payload={"trigger": "manual_merge"},
        ))

    db.commit()
    db.refresh(merged)

    try:
        await emit_to_user(str(current_user.id), COMMITMENT_DETECTED, {
            "id": str(merged.id),
            "description": merged.description,
            "compositionOrigin": "manual_merge",
        })
    except Exception:
        pass

    return CommitmentResponse.model_validate(merged)


@router.post("/merge-waiting-on", response_model=CommitmentResponse)
async def merge_waiting_on(
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Merge 2+ COUNTERPARTY (waiting-on) commitments from the same thread + same
    counterparty into ONE row (Maya/mpg: one email spawned several near-duplicate
    "waiting on John" cards).

    Unlike POST /merge (which composes user_commitments into a NEW detected row), this
    uses keep-primary semantics: the earliest source that already backs a pending Task
    becomes the survivor — its id, project history, and Task are preserved (addresses the
    "I'd lose the project history / AI layer" concern) — and the rest are folded into it,
    dismissed, and their now-stranded Tasks DELETED (deleting, not completing, avoids a
    false "counterparty finished" signal). Enforces R1 (same thread) + R2 (same
    counterparty). All inputs must be counterparty_commitment. Reversible via POST /{id}/split.
    """
    commitment_ids = payload.get("commitment_ids") or []
    if not isinstance(commitment_ids, list) or len(commitment_ids) < 2:
        raise HTTPException(status_code=400, detail="Provide at least two commitment_ids to merge.")
    try:
        ids = [UUID(x) for x in commitment_ids]
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid commitment_id format.")

    commitments = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.id.in_(ids),
    ).all()
    if len(commitments) != len(set(ids)):
        raise HTTPException(status_code=404, detail="One or more commitments not found.")

    # Class — only waiting-on (counterparty) rows on this endpoint.
    if any(c.outputClass != OutputClass.counterparty_commitment for c in commitments):
        raise HTTPException(
            status_code=400,
            detail="This endpoint only merges waiting-on (counterparty) commitments.",
        )

    # R1 — same thread. R2 — same counterparty (email/domain, else name).
    thread_ids = {c.sourceThreadId for c in commitments}
    if len(thread_ids) > 1 or None in thread_ids:
        raise HTTPException(status_code=400, detail="Merge requires all commitments to share the same email thread.")
    cp_keys = {((c.counterpartyEmailOrDomain or c.counterpartyName) or "").strip().lower() for c in commitments}
    if len(cp_keys) > 1:
        raise HTTPException(status_code=400, detail="Merge requires all commitments to share the same counterparty.")

    now = datetime.now(timezone.utc)
    OPEN_TASK_STATES = [
        TaskStatus.pending, TaskStatus.needs_attention,
        TaskStatus.not_categorized, TaskStatus.scheduled,
    ]

    # Gather backing Tasks per commitment once.
    tasks_by_commitment: Dict[UUID, List[Task]] = {}
    for c in commitments:
        tasks_by_commitment[c.id] = db.query(Task).filter(
            Task.userId == current_user.id,
            Task.commitmentId == c.id,
        ).all()
    ids_with_open_task = {
        cid for cid, ts in tasks_by_commitment.items()
        if any(t.status in OPEN_TASK_STATES for t in ts)
    }

    keeper, others, join_description = _plan_waiting_on_merge(commitments, ids_with_open_task, now)

    # AI-synthesize a single "waiting on {person}" line (counterparty framing) instead of
    # the plain "a; b; c" join. Falls back to the join when the synthesizer punts to its
    # generic template ("{name} (multiple items)") — the join carries more detail than that.
    from app.services.detection.commitment_detector import DetectedCommitment
    from app.services.detection.description_synthesizer import synthesize_description
    cp_name = next((c.counterpartyName for c in commitments if c.counterpartyName), None) or "them"
    dc_atomics = [
        DetectedCommitment(
            type=c.type.value if c.type else "received",
            direction=c.direction.value if c.direction else "received",
            explicit_or_implicit=(c.explicitOrImplicit.value if c.explicitOrImplicit else "explicit"),
            description=c.description or "",
            source_text=c.sourceText or "",
            title=c.title or "",
            estimated_minutes=c.estimatedMinutes or 15,
            flags=list(c.flags or []),
            confidence=dict(c.confidence or {}),
        ) for c in commitments
    ]
    desc_result = synthesize_description(
        db=db, user_id=current_user.id, atomics=dc_atomics,
        counterparty_name=cp_name, composed_type="received", framing="counterparty",
    )
    merged_description = desc_result.description if desc_result.source != "fallback" else join_description

    # atomicRecord (constituents) so POST /{id}/split can restore later.
    ordered = [keeper] + others
    atomic_record = [{
        "type": c.type.value if c.type else "standard",
        "direction": c.direction.value if c.direction else "received",
        "explicit_or_implicit": c.explicitOrImplicit.value if c.explicitOrImplicit else "explicit",
        "description": c.description,
        "source_text": c.sourceText,
        "title": c.title,
        "estimated_minutes": c.estimatedMinutes,
        "flags": list(c.flags or []),
        "confidence": dict(c.confidence or {}),
        "output_class": OutputClass.counterparty_commitment.value,
        "counterparty_name": c.counterpartyName,
        "counterparty_email_or_domain": c.counterpartyEmailOrDomain,
        "manual_merge_source_commitment_id": str(c.id),
    } for c in ordered]

    # Promote keeper into the merged row (id/status/history/Task preserved).
    original_keeper_description = keeper.description
    keeper.description = merged_description
    keeper.title = keeper.title or merged_description[:80]
    joined_src = "\n---\n".join(c.sourceText or "" for c in ordered if c.sourceText)
    if joined_src:
        keeper.sourceText = joined_src
    keeper.compositionOrigin = CompositionOrigin.manual_merge
    keeper.atomicRecord = atomic_record
    meta = dict(keeper.compositionMetadata or {})
    meta.update({
        "rule_match_signature": {"decision": "manual_merge_counterparty"},
        "atomic_count": len(ordered),
        "source_message_id": keeper.sourceId,
        "original_description": merged_description,
        "keeper_original_description": original_keeper_description,
        "merged_source_commitment_ids": [str(c.id) for c in others],
        "llm_description_model": desc_result.model_name,
        "llm_description_source": desc_result.source,
    })
    keeper.compositionMetadata = meta

    # Keeper's Task(s) reflect the merged text.
    for t in tasks_by_commitment.get(keeper.id, []):
        t.title = merged_description[:120]

    # Dismiss the others + delete their stranded Tasks (subtasks cascade; telemetry SET NULL).
    deleted_task_ids: List[str] = []
    for c in others:
        c.status = CommitmentStatus.dismissed
        c.dismissedAt = now
        c.expiryReason = "merged"
        for t in tasks_by_commitment.get(c.id, []):
            deleted_task_ids.append(str(t.id))
            db.delete(t)

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=keeper.id,
        userId=current_user.id,
        eventType=CommitmentEventType.composition_manual_merge,
        actor=current_user.email,
        payload={
            "kind": "counterparty",
            "kept_commitment_id": str(keeper.id),
            "source_commitment_ids": [str(c.id) for c in others],
            "atomic_count": len(ordered),
            "deleted_task_ids": deleted_task_ids,
        },
    ))

    db.commit()
    db.refresh(keeper)

    try:
        await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
            "id": str(keeper.id),
            "status": keeper.status.value if keeper.status else None,
            "compositionOrigin": "manual_merge",
        })
    except Exception:
        pass

    return CommitmentResponse.model_validate(keeper)
