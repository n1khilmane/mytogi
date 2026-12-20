"""Sub-actions, kind-override, history, view-kind-flag."""


import uuid as uuid_mod
from typing import Any, Dict, List
from uuid import UUID

import structlog
from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import (
    Commitment,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    OutputClass,
    User,
)

# Event names
from app.routes.commitments._shared import (
    _build_reasoning_summary,
)

logger = structlog.get_logger()


router = APIRouter()


@router.patch("/{commitment_id}/sub-actions/{index}", response_model=List[Dict[str, Any]])
async def update_sub_action(
    commitment_id: UUID,
    index: int,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update one sub-action (atomicRecord entry) of a composed commitment — toggle
    its `done` flag and/or edit its label. Check-off only: this does NOT change the
    parent commitment's status or emit a completion signal; it's a per-item checklist
    marker. Returns the full updated atomicRecord so the caller can re-render."""
    from sqlalchemy.orm.attributes import flag_modified

    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if commitment is None:
        raise HTTPException(status_code=404, detail="Commitment not found.")

    record = list(commitment.atomicRecord or [])
    if not (0 <= index < len(record)):
        raise HTTPException(status_code=404, detail="Sub-action index out of range.")

    entry = dict(record[index]) if isinstance(record[index], dict) else {}
    if "done" in payload:
        entry["done"] = bool(payload.get("done"))
    if payload.get("title") is not None:
        new_title = str(payload["title"]).strip()
        if new_title:
            entry["title"] = new_title
    record[index] = entry

    commitment.atomicRecord = record
    flag_modified(commitment, "atomicRecord")
    db.commit()
    return record


@router.post("/{commitment_id}/kind-override")
async def kind_override(
    commitment_id: UUID,
    payload: Dict[str, Any] = Body(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Single-click flip of internal/external classification for an actor.

    Spec A §Internal/External Classification: the override propagates globally
    to all open counterparty records involving the resolved PersonEntity.
    """
    from app.models import CounterpartyKind, PersonEntity

    new_kind = payload.get("kind")
    if new_kind not in ("internal", "external"):
        raise HTTPException(status_code=400, detail="kind must be 'internal' or 'external'")

    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")
    if not commitment.counterpartyEmailOrDomain:
        raise HTTPException(status_code=400, detail="Commitment has no resolvable counterparty")

    actor_key = commitment.counterpartyEmailOrDomain.lower()
    # Best-effort person-entity resolution: exact email match first, then domain match.
    person = db.query(PersonEntity).filter(
        PersonEntity.userId == current_user.id,
        PersonEntity.canonicalEmail == actor_key,
    ).first()
    if person:
        person.counterpartyKindOverride = new_kind

    # Propagate to all open counterparty records for this email-or-domain.
    affected = db.query(Commitment).filter(
        Commitment.userId == current_user.id,
        Commitment.outputClass == OutputClass.counterparty_commitment,
        Commitment.status.in_([CommitmentStatus.detected, CommitmentStatus.pending]),
        Commitment.counterpartyEmailOrDomain == commitment.counterpartyEmailOrDomain,
    ).all()
    try:
        kind_enum = CounterpartyKind(new_kind)
    except ValueError:
        kind_enum = CounterpartyKind.external
    for row in affected:
        row.counterpartyKind = kind_enum
        # Visual indicator on next view: stash a flag in JSONB. UI clears on view.
        flags = list(row.flags or [])
        if "kind_override_pending_view" not in flags:
            flags.append("kind_override_pending_view")
        row.flags = flags

    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=commitment.id,
        contextId=commitment.primaryContextId,
        userId=current_user.id,
        eventType=CommitmentEventType.counterparty_kind_overridden,
        actor=current_user.email,
        payload={
            "actor": commitment.counterpartyEmailOrDomain,
            "new_kind": new_kind,
            "person_entity_id": str(person.id) if person else None,
            "propagated_commitment_ids": [str(r.id) for r in affected],
        },
    ))
    db.commit()
    return {
        "commitment_id": str(commitment.id),
        "actor": commitment.counterpartyEmailOrDomain,
        "new_kind": new_kind,
        "propagated_count": len(affected),
    }


@router.get("/{commitment_id}/history")
async def get_history(
    commitment_id: UUID,
    include_reasoning_summary: bool = Query(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Edit history surface (Spec A §State Machine and History).

    Returns meaningful events reverse-chrono. Cosmetic edits aggregate into
    a single 'minor_edits' entry per source. When include_reasoning_summary=true,
    a lazy human-readable summary is generated per entry from the payload.
    """
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")

    events = db.query(CommitmentEventLog).filter(
        CommitmentEventLog.commitmentId == commitment_id,
        CommitmentEventLog.userId == current_user.id,
    ).order_by(desc(CommitmentEventLog.createdAt)).all()

    meaningful: List[Dict[str, Any]] = []
    cosmetic_count = 0
    for e in events:
        payload = e.payload or {}
        evt_type = e.eventType.value if e.eventType else ""
        is_cosmetic = (
            evt_type == "counterparty_record_updated"
            and payload.get("meaningful") is False
        )
        if is_cosmetic:
            cosmetic_count += 1
            continue
        entry: Dict[str, Any] = {
            "id": str(e.id),
            "event_type": evt_type,
            "actor": e.actor,
            "created_at": e.createdAt.isoformat() if e.createdAt else None,
            "payload": payload,
        }
        if include_reasoning_summary:
            entry["reasoning_summary"] = _build_reasoning_summary(evt_type, payload)
        meaningful.append(entry)

    return {
        "commitment_id": str(commitment_id),
        "events": meaningful,
        "minor_edits": cosmetic_count,
    }


@router.post("/{commitment_id}/view-kind-flag")
async def clear_kind_override_view_flag(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Clear the visual 'kind override' indicator when the user views the record."""
    commitment = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=404, detail="Commitment not found")
    flags = list(commitment.flags or [])
    if "kind_override_pending_view" in flags:
        flags.remove("kind_override_pending_view")
        commitment.flags = flags
        db.commit()
    return {"id": str(commitment.id), "cleared": True}
