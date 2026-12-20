"""Shared helpers + socket event names for the commitments route package."""


from typing import Any, Dict, List, Optional
from uuid import UUID

import structlog
from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CounterpartyKind,
    EmailProcessed,
    MeetingProcessed,
    SignalSourceType,
    TaskSource,
    User,
)

# Event names


logger = structlog.get_logger()


COMMITMENT_DETECTED = "commitment:detected"
COMMITMENT_STATUS_CHANGED = "commitment:status_changed"
COMMITMENT_SCORED = "commitment:scored"
COMMITMENT_COMPLETED = "commitment:completed"
COMMITMENT_REOPENED = "commitment:reopened"
TASK_CREATED = "task:created"
TASK_UPDATED = "task:updated"


def resolve_source_thread_id(db: Session, user_id: UUID, message_id: str, thread_id: Optional[str]) -> Optional[str]:
    """Hex thread id to store on a manual add so contextual-commitments (thread-scoped) finds it.

    The sidebar sometimes sends no threadId, or 'thread-a:r<n>' (user-started threads), which
    normalizes to a non-hex value the feed never matches. Both fall back to the thread the scan
    recorded for the message; else the normalized client value is kept.
    """
    from app.routes.gmail import _resolve_thread_id
    from app.utils import normalize_gmail_id
    hex_msg = normalize_gmail_id(message_id)
    resolved = _resolve_thread_id(db, user_id, hex_msg, thread_id)
    if resolved:
        return resolved
    row = db.query(EmailProcessed.threadId).filter(
        EmailProcessed.userId == user_id, EmailProcessed.emailId == hex_msg,
    ).first()
    if row and row[0]:
        return row[0]
    return normalize_gmail_id(thread_id) if thread_id else None


def require_ui_v14() -> None:
    """Rollout 06 gate: the v14 endpoints do not exist while ENABLE_UI_V14 is off."""
    if not settings.ENABLE_UI_V14:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def counterparty_kind_for(cp_email: Optional[str], who: Optional[str], user: User) -> CounterpartyKind:
    """internal when the counterparty shares the user's email domain, external when a
    person is named without a resolvable domain, sentinel when there is nobody
    (the rule the manual-add paths use)."""
    if cp_email:
        cp_domain = cp_email.split("@")[-1].lower().strip()
        own_domain = (user.email or "").split("@")[-1].lower().strip()
        return CounterpartyKind.internal if cp_domain and cp_domain == own_domain else CounterpartyKind.external
    if who:
        return CounterpartyKind.external
    return CounterpartyKind.sentinel


def _signal_source_to_task_source(src: Optional[SignalSourceType]) -> Optional[TaskSource]:
    """Map detection-pipeline source enum to the Task.source enum."""
    if src is None:
        return None
    if src == SignalSourceType.email:
        return TaskSource.email
    if src == SignalSourceType.meeting:
        return TaskSource.meeting
    return None


def _resolve_source_processed_ids(
    db: Session,
    commitment: Commitment,
    user_id: UUID,
) -> tuple[Optional[UUID], Optional[UUID]]:
    """Look up EmailProcessed.id / MeetingProcessed.id from the commitment's source.

    Returns (emailProcessedId, meetingProcessedId). At most one is non-None.
    Used so SuggestionFeedback rows can be joined back to the source artifact
    for richer post-hoc analysis (Fix 7).
    """
    if not commitment.sourceId:
        return None, None
    try:
        if commitment.sourceType == SignalSourceType.email:
            ep = db.query(EmailProcessed).filter(
                EmailProcessed.emailId == commitment.sourceId,
                EmailProcessed.userId == user_id,
            ).first()
            return (ep.id if ep else None), None
        if commitment.sourceType == SignalSourceType.meeting:
            mp = db.query(MeetingProcessed).filter(
                MeetingProcessed.meetingId == commitment.sourceId,
                MeetingProcessed.userId == user_id,
            ).first()
            return None, (mp.id if mp else None)
    except Exception as e:
        logger.warning("source_processed_id_lookup_failed", error=str(e), commitment_id=str(commitment.id))
    return None, None


def _plan_waiting_on_merge(commitments, ids_with_open_task, now):
    """Pure planner for a counterparty (waiting-on) merge. Returns
    (keeper, others, merged_description).

    Keeper = earliest source that already backs an open Task (so its Task + project
    history survive the merge); else the earliest overall. Deterministic tie-break on id.
    Merged description = distinct source descriptions joined, in reading order.
    """
    def _created(c):
        return c.createdAt or now

    ordered = sorted(commitments, key=lambda c: (_created(c), str(c.id)))
    with_task = [c for c in ordered if c.id in ids_with_open_task]
    keeper = with_task[0] if with_task else ordered[0]
    others = [c for c in ordered if c.id != keeper.id]

    seen: List[str] = []
    for c in ordered:
        d = (c.description or "").strip()
        if d and d not in seen:
            seen.append(d)
    merged_description = "; ".join(seen)[:300] or (keeper.description or "")
    return keeper, others, merged_description


def _build_reasoning_summary(event_type: str, payload: Dict[str, Any]) -> str:
    """Generate a concise human-readable summary line from an event's raw payload.

    Lazy summary — deterministic transformation, no LLM call. The spec calls for
    an LLM-generated summary for richer events; that's a future enhancement.
    """
    reasoning = payload.get("reasoning") or ""
    if event_type == "counterparty_record_updated":
        diff = payload.get("diff") or {}
        if "description" in diff:
            return f"Updated action: {diff['description'].get('after', '')[:120]}"
        if "due_date" in diff:
            return f"Updated due date: {diff['due_date'].get('after')}"
        if "owner" in diff:
            return f"Updated actor: {diff['owner'].get('after')}"
    if event_type == "counterparty_record_closed_terminal":
        return f"Closed (terminal): {reasoning[:160]}"
    if event_type == "counterparty_record_closed_with_successor":
        return f"Closed with successor: {reasoning[:160]}"
    if event_type == "context_state_changed":
        prev = payload.get("previous_state")
        new = payload.get("new_state")
        return f"Context state {prev} → {new}"
    if event_type == "partial_response_successor_spawned":
        gen = payload.get("lineage_generation")
        return f"Successor spawned (lineage gen {gen})"
    if event_type == "counterparty_kind_overridden":
        actor = payload.get("actor")
        new_kind = payload.get("new_kind")
        return f"Actor {actor} flagged as {new_kind}"
    if reasoning:
        return reasoning[:200]
    return event_type.replace("_", " ").capitalize()
