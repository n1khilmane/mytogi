"""Helpers for feedback capture: diffing, snapshot serialization, failure-stage mapping."""
import json
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Optional, Tuple
from uuid import UUID

from sqlalchemy import and_, or_, select

from app.config import settings
from app.models import CommitmentStatus, FailureStage, FeedbackType, OutputClass, SuggestionFeedback
from app.models.feedback import ticket_criteria

DISMISS_REASON_TO_STAGE: Dict[str, FailureStage] = {
    "not_a_commitment": FailureStage.detection,
    "spam": FailureStage.kill_filter,
    "not_mine": FailureStage.detection,
    "too_vague": FailureStage.detection,
    "wrong_due_date": FailureStage.detection,
    "already_done": FailureStage.dedup,
    "duplicate": FailureStage.dedup,
    "low_priority": FailureStage.scoring,
    "other": FailureStage.unknown,
    # WOO (counterparty) dismiss reasons
    "not_a_woo": FailureStage.detection,
    "wrong_person": FailureStage.detection,
    "already_received": FailureStage.dedup,
    "im_the_one_who_owes": FailureStage.detection,
    "wrong_date": FailureStage.detection,
    "no_longer_relevant": FailureStage.unknown,
    # Closure-suggestion dismiss reasons
    "closure_wrong_match": FailureStage.detection,
    "closure_still_open": FailureStage.detection,
    # Completion "No" (Ch2/Ch3 confirm-prompt reject) reasons — completion classifier misfired
    # "Already done — Togi missed this": user attributed a close to an email Ch2/Ch3 never acted on.
    "missed_completion": FailureStage.detection,
    "not_done_yet": FailureStage.detection,
    "partly_done": FailureStage.detection,
    "wrong_commitment": FailureStage.detection,
    "wrong_email": FailureStage.detection,
    # Completion Undo reasons — auto/manual close was wrong
    "not_actually_done": FailureStage.detection,
    "premature": FailureStage.detection,
    # "Just clearing it" — user says nothing is wrong; no pipeline stage failed.
    "no_dev_attention": FailureStage.unknown,
}

# Skip-like reasons land pre-triaged on INSERT (see models/feedback.py); re-exported here
# for callers that only need the set.
from app.models.feedback import AUTO_NO_ACTION_REASONS  # noqa: E402,F401

DEV_STATUSES = ("new", "in_progress", "discuss", "long_term", "verifying", "done", "archived")
# Statuses that can be late: New against its 2-working-day limit, the rest against
# the target date. Long Term, Done and Archived are never overdue.
SLA_ACTIVE_STATUSES = ("new", "in_progress", "discuss", "verifying")
CLOSED_STATUSES = ("done", "archived")
PRIORITIES = ("low", "med", "high")
AREAS = ("ui", "backend", "detection")  # where the fix lives; set at triage
VERIFY_STEPS = ("internal", "founders", "beta", "everyone")

SLA_STATES = ("ok", "due_soon", "overdue")

# Ticket type shown on the board. System rows map from feedbackType; reject (completion
# prompt "No"), undo (reopened auto-close) and reopen are the user rejecting something
# Togi did, so they read as Dismissed.
_TICKET_TYPE = {
    "dismiss": "dismissed", "reject": "dismissed", "undo": "dismissed", "reopen": "dismissed",
    "confirm": "dismissed", "false_negative": "missed", "edit": "edited",
    "manual_ui": "ui", "manual_backend": "backend",
}
TICKET_TYPES = ("dismissed", "missed", "edited", "ui", "backend")


def ticket_type(feedback_type: Any) -> str:
    v = feedback_type.value if hasattr(feedback_type, "value") else str(feedback_type)
    return _TICKET_TYPE.get(v, "dismissed")


def feedback_types_for(ticket: str) -> list:
    """FeedbackType values behind a board ticket type (dashboard ?ticketType= filter)."""
    return [FeedbackType(k) for k, v in _TICKET_TYPE.items() if v == ticket]


def _add_workdays(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def new_limit_date(created: datetime) -> date:
    """Last day a ticket may sit in New: the FEEDBACK_NEW_LIMIT_WORKDAYS-th weekday after
    the (UTC) creation day. Mon -> Wed, Fri/Sat/Sun -> Tue."""
    if created.tzinfo is not None:
        created = created.astimezone(timezone.utc)
    return _add_workdays(created.date(), settings.FEEDBACK_NEW_LIMIT_WORKDAYS)


def _latest_created_day(pred, today: date, workdays: Optional[int] = None) -> date:
    """Latest start day D with pred(D + `workdays` weekdays) (default: the New limit).
    The deadline is non-decreasing in D, so walk back from today."""
    n = settings.FEEDBACK_NEW_LIMIT_WORKDAYS if workdays is None else workdays
    d = today
    while not pred(_add_workdays(d, n)):
        d -= timedelta(days=1)
    return d


def discuss_limit_date(entered: datetime) -> date:
    """Last day a ticket may sit in Discuss without a target date: the
    FEEDBACK_DISCUSS_LIMIT_WORKDAYS-th weekday after it entered Discuss (UTC)."""
    if entered.tzinfo is not None:
        entered = entered.astimezone(timezone.utc)
    return _add_workdays(entered.date(), settings.FEEDBACK_DISCUSS_LIMIT_WORKDAYS)


def default_review_on(today: Optional[date] = None) -> date:
    """Default Long Term review date: FEEDBACK_LONG_TERM_REVIEW_DAYS from today."""
    return (today or datetime.now(timezone.utc).date()) + timedelta(days=settings.FEEDBACK_LONG_TERM_REVIEW_DAYS)


def due_for_review_criteria(now: Optional[datetime] = None):
    """SQL: Long Term tickets due for review: the review date has come, or the ticket
    it waits on (reviewAfterId) is done / archived."""
    from sqlalchemy.orm import aliased

    today = (now or datetime.now(timezone.utc)).date()
    blocker = aliased(SuggestionFeedback)
    blocker_closed = (
        select(blocker.id)
        .where(blocker.id == SuggestionFeedback.reviewAfterId, blocker.devStatus.in_(CLOSED_STATUSES))
        .exists()
    )
    return and_(
        SuggestionFeedback.devStatus == "long_term",
        or_(SuggestionFeedback.reviewOn <= today, blocker_closed),
    )


def feedback_sla_start() -> Optional[datetime]:
    """Rows created before this instant carry no New limit (the backlog at cutover)."""
    start = settings.FEEDBACK_SLA_START_AT
    if start is not None and start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    return start


def _day_state(deadline: date, today: date) -> str:
    return "overdue" if deadline < today else "due_soon" if deadline == today else "ok"


def feedback_sla(fb: Any, now: Optional[datetime] = None) -> Tuple[Optional[datetime], Optional[str]]:
    """(slaDueAt, slaState) for a feedback row:
    - new: due at the end of new_limit_date(createdAt); rows created before
      FEEDBACK_SLA_START_AT are exempt.
    - in_progress / discuss / verifying: due at the end of devTargetDate, if set.
    - discuss without a target: due FEEDBACK_DISCUSS_LIMIT_WORKDAYS weekdays after it
      entered Discuss (devStatusAt), so "needs discussion" can't sit quietly.
    - otherwise (no target, long_term, done, archived) -> (None, None).
    due_soon = the deadline is today. feedback_sla_criteria() is the SQL mirror."""
    status = fb.devStatus or "new"
    # a grouped case never goes red, its ticket does (same as ticket_criteria() in the SQL mirror)
    if status not in SLA_ACTIVE_STATUSES or fb.createdAt is None or getattr(fb, "groupId", None) is not None:
        return None, None
    today = (now or datetime.now(timezone.utc)).date()
    if status == "new":
        created = fb.createdAt if fb.createdAt.tzinfo else fb.createdAt.replace(tzinfo=timezone.utc)
        start = feedback_sla_start()
        if start is not None and created < start:
            return None, None
        deadline = new_limit_date(created)
    else:
        deadline = getattr(fb, "devTargetDate", None)
        entered = getattr(fb, "devStatusAt", None)
        if deadline is None and status == "discuss" and entered is not None:
            deadline = discuss_limit_date(entered if entered.tzinfo else entered.replace(tzinfo=timezone.utc))
        if deadline is None:
            return None, None
    return datetime.combine(deadline + timedelta(days=1), time.min, tzinfo=timezone.utc), _day_state(deadline, today)


def feedback_new_over_criteria(now: Optional[datetime] = None):
    """SQL: tickets past the New limit (the "over 2 days in New" count)."""
    today = (now or datetime.now(timezone.utc)).date()
    last_over = _latest_created_day(lambda dl: dl < today, today)
    clauses = [
        ticket_criteria(),
        SuggestionFeedback.devStatus == "new",
        SuggestionFeedback.createdAt < datetime.combine(last_over + timedelta(days=1), time.min, tzinfo=timezone.utc),
    ]
    start = feedback_sla_start()
    if start is not None:
        clauses.append(SuggestionFeedback.createdAt >= start)
    return and_(*clauses)


def feedback_sla_criteria(state: str, now: Optional[datetime] = None):
    """SQLAlchemy filter selecting the rows whose feedback_sla() state is `state`
    ("due_soon" | "overdue"). Drives the dashboard ?sla= filter and the counters.
    Tickets only: grouped cases (groupId set) never carry a deadline."""
    now = now or datetime.now(timezone.utc)
    today = now.date()
    last_over = _latest_created_day(lambda dl: dl < today, today)
    last_due = _latest_created_day(lambda dl: dl <= today, today)
    day_start = lambda d: datetime.combine(d, time.min, tzinfo=timezone.utc)  # noqa: E731
    new_clock = [ticket_criteria(), SuggestionFeedback.devStatus == "new"]
    start = feedback_sla_start()
    if start is not None:
        new_clock.append(SuggestionFeedback.createdAt >= start)
    dated = [
        ticket_criteria(),
        SuggestionFeedback.devStatus.in_(("in_progress", "discuss", "verifying")),
        SuggestionFeedback.devTargetDate.isnot(None),
    ]
    n_discuss = settings.FEEDBACK_DISCUSS_LIMIT_WORKDAYS
    d_over = _latest_created_day(lambda dl: dl < today, today, n_discuss)
    d_due = _latest_created_day(lambda dl: dl <= today, today, n_discuss)
    discuss = [ticket_criteria(), SuggestionFeedback.devStatus == "discuss",
               SuggestionFeedback.devTargetDate.is_(None), SuggestionFeedback.devStatusAt.isnot(None)]
    if state == "overdue":
        return or_(
            and_(*new_clock, SuggestionFeedback.createdAt < day_start(last_over + timedelta(days=1))),
            and_(*dated, SuggestionFeedback.devTargetDate < today),
            and_(*discuss, SuggestionFeedback.devStatusAt < day_start(d_over + timedelta(days=1))),
        )
    return or_(
        and_(*new_clock,
             SuggestionFeedback.createdAt >= day_start(last_over + timedelta(days=1)),
             SuggestionFeedback.createdAt < day_start(last_due + timedelta(days=1))),
        and_(*dated, SuggestionFeedback.devTargetDate == today),
        and_(*discuss,
             SuggestionFeedback.devStatusAt >= day_start(d_over + timedelta(days=1)),
             SuggestionFeedback.devStatusAt < day_start(d_due + timedelta(days=1))),
    )


def derive_title(fb: Any, email_subject: Optional[str] = None) -> str:
    """Card title: the stored one (manual / renamed), else built from type, reason
    and source (the backfill rule in the spec, computed on read)."""
    if getattr(fb, "title", None):
        return fb.title
    kind = ticket_type(fb.feedbackType)
    reason = (fb.reasonCategory or "").replace("_", " ").strip()
    if kind == "edited":
        fields = ", ".join(sorted((fb.editDiff or {}).keys())) or "details"
        head = f"Edited {fields}"
    elif kind == "missed":
        head = "Missed commitment"
    else:
        head = f"Dismissed: {reason}" if reason else "Dismissed"
    return f"{head} · {email_subject}" if email_subject else head


def derive_failure_stage(reason_category: Optional[str]) -> Optional[FailureStage]:
    """Map a dismiss reason category to the pipeline stage that produced the error."""
    if reason_category is None:
        return None
    return DISMISS_REASON_TO_STAGE.get(reason_category, FailureStage.unknown)


def _normalize_text(v: Any) -> Any:
    if isinstance(v, str):
        return v.strip()
    return v


def compute_suggestion_diff(
    suggestion: Any,
    overrides: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """
    Diff an AISuggestion row against the override payload used on accept.

    Returns: {field: {before, after}} for fields that actually changed.
    Skips fields where override is None (user didn't touch them).
    Ignores whitespace-only changes on title/description.
    """
    diff: Dict[str, Dict[str, Any]] = {}

    field_map = {
        "title": ("title", "title"),
        "description": ("description", "description"),
        "priority": ("priority", "suggestedPriority"),
        "dueDate": ("dueDate", "suggestedDueDate"),
        "estimatedMinutes": ("estimatedMinutes", "estimatedMinutes"),
        "notes": ("notes", "notes"),
    }

    for override_key, (output_key, suggestion_attr) in field_map.items():
        new_val = overrides.get(override_key)
        if new_val is None:
            continue

        old_val = getattr(suggestion, suggestion_attr, None)

        if output_key in ("title", "description"):
            if _normalize_text(old_val) == _normalize_text(new_val):
                continue

        if old_val == new_val:
            continue

        diff[output_key] = {
            "before": _serialize(old_val),
            "after": _serialize(new_val),
        }

    return diff


def _serialize(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    return v


def snapshot_suggestion(suggestion: Any) -> Dict[str, Any]:
    """Full JSON snapshot of an AISuggestion row, safe to store in JSONB."""
    if not hasattr(suggestion, "__table__"):
        return {}
    out: Dict[str, Any] = {}
    for col in suggestion.__table__.columns:
        val = getattr(suggestion, col.name, None)
        out[col.name] = _to_jsonable(val)
    return out


def snapshot_commitment(commitment: Any) -> Dict[str, Any]:
    """JSON snapshot of a Commitment row, safe to store in JSONB.
    Same shape as snapshot_suggestion; uses SQLAlchemy column iteration.
    """
    if not hasattr(commitment, "__table__"):
        return {}
    out: Dict[str, Any] = {}
    for col in commitment.__table__.columns:
        val = getattr(commitment, col.name, None)
        out[col.name] = _to_jsonable(val)
    return out


def _to_jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, UUID):
        return str(v)
    if hasattr(v, "value"):
        return v.value
    try:
        json.dumps(v)
        return v
    except (TypeError, ValueError):
        return str(v)


EDIT_COALESCE_MINUTES = 60


def record_edit_diff(
    db: Any,
    user: Any,
    commitment: Any,
    edit_diff: Dict[str, Dict[str, Any]],
    *,
    original_snapshot: Optional[Dict[str, Any]] = None,
    email_processed_id: Optional[UUID] = None,
    pipeline: Optional[str] = None,
) -> Optional[SuggestionFeedback]:
    """Write ONE edit-feedback row for `{field: {before, after}}`.

    Rapid edits coalesce into the most recent edit row for this commitment inside
    EDIT_COALESCE_MINUTES (no per-field spam): the merged diff keeps the earliest
    `before` and the latest `after` per field. Pipeline follows the row's flow.
    Used by PATCH /commitments (inline edits), the who-strip people changes and
    POST /feedback/field-change (rollout 06). Returns the row, or None for an empty diff.
    """
    if not edit_diff:
        return None
    if pipeline is None:
        # Callers that mutate the row first (hand-off) pass the pre-mutation pipeline.
        if commitment.outputClass == OutputClass.counterparty_commitment:
            pipeline = "closure_v1" if commitment.status == CommitmentStatus.completed else "counterparty_v1"
        else:
            pipeline = "commitment_v1"
    recent = db.query(SuggestionFeedback).filter(
        SuggestionFeedback.commitmentId == commitment.id,
        SuggestionFeedback.feedbackType == FeedbackType.edit,
        SuggestionFeedback.createdAt >= datetime.now(timezone.utc) - timedelta(minutes=EDIT_COALESCE_MINUTES),
    ).order_by(SuggestionFeedback.createdAt.desc()).first()
    # Never merge into a row that is already grouped or that the user flagged: new
    # fields would silently change what that ticket is about (and its grouping key).
    if recent is not None and (
        recent.groupId is not None or (settings.FEEDBACK_EDIT_FLAG_REQUIRED and recent.userFlagged)
    ):
        recent = None
    if recent is not None:
        merged = dict(recent.editDiff or {})
        for k, v in edit_diff.items():
            merged[k] = {"before": (merged.get(k) or {}).get("before", v.get("before")), "after": v.get("after")}
        recent.editDiff = merged  # reassign so SQLAlchemy detects the JSONB change
        return recent
    row = SuggestionFeedback(
        userId=user.id,
        feedbackType=FeedbackType.edit,
        commitmentId=commitment.id,
        emailProcessedId=email_processed_id,
        pipeline=pipeline,
        editDiff=dict(edit_diff),
        originalSuggestion=original_snapshot or snapshot_commitment(commitment),
        commitmentType=commitment.type,
        flags=commitment.flags,
    )
    db.add(row)
    db.flush()
    return row
