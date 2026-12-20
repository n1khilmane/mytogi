"""The single write path for architecture_history. Callers never insert rows ad hoc.

Rows are added to the caller's session and never committed here, so a History row
lands in the same transaction as the change it describes.
"""
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import ArchitectureHistory

ENTITY_TYPES = ("commitment", "initiative", "person")
ACTOR_TYPES = ("togi", "person", "external")
LIFECYCLE_EVENTS = ("created", "accepted", "acknowledged", "done", "dropped", "withdrawn")
# Events the derived layer also reads (derived.facts_from_history).
AUX_EVENTS = ("nudge", "blocked", "unblocked", "due_changed")


def _check(entity_type: str, actor_type: str) -> None:
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"unknown entityType {entity_type!r}")
    if actor_type not in ACTOR_TYPES:
        raise ValueError(f"unknown actorType {actor_type!r}")


def record_change(
    db: Session, *, user_id: UUID, entity_type: str, entity_id: UUID, field: str,
    old: Any, new: Any, actor_type: str, actor_ref: str | None = None,
    occurred_at: datetime | None = None,
) -> ArchitectureHistory | None:
    """One property change. A no-op change writes nothing."""
    _check(entity_type, actor_type)
    if old == new:
        return None
    row = ArchitectureHistory(
        userId=user_id, entityType=entity_type, entityId=entity_id, kind="change",
        field=field, oldValue=old, newValue=new, actorType=actor_type, actorRef=actor_ref,
    )
    if occurred_at is not None:
        row.occurredAt = occurred_at
    db.add(row)
    return row


def record_event(
    db: Session, *, user_id: UUID, entity_type: str, entity_id: UUID, event: str,
    actor_type: str, actor_ref: str | None = None, payload: dict | None = None,
    occurred_at: datetime | None = None,
) -> ArchitectureHistory:
    _check(entity_type, actor_type)
    if event not in LIFECYCLE_EVENTS + AUX_EVENTS:
        raise ValueError(f"unknown event {event!r}")
    row = ArchitectureHistory(
        userId=user_id, entityType=entity_type, entityId=entity_id, kind="event",
        eventName=event, actorType=actor_type, actorRef=actor_ref, payload=payload,
    )
    if occurred_at is not None:
        row.occurredAt = occurred_at
    db.add(row)
    return row


def event_rows(db: Session, entity_type: str, entity_id: UUID) -> list[tuple[str, datetime, dict | None]]:
    """(eventName, occurredAt, payload) in time order — the input to derived.facts_from_history."""
    rows = (
        db.query(ArchitectureHistory.eventName, ArchitectureHistory.occurredAt, ArchitectureHistory.payload)
        .filter(
            ArchitectureHistory.entityType == entity_type,
            ArchitectureHistory.entityId == entity_id,
            ArchitectureHistory.kind == "event",
        )
        .order_by(ArchitectureHistory.occurredAt)
        .all()
    )
    return [(r[0], r[1], r[2]) for r in rows]
