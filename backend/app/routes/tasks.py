"""Task management routes."""
import re
from datetime import datetime, timezone
from typing import List, Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import case, desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import settings
from app.database import get_db
from app.models import (
    ClosureChannel,
    Commitment,
    CommitmentEventLog,
    CommitmentStatus,
    EmailProcessed,
    ExecutionTelemetry,
    FollowupDraft,
    FollowupDraftStatus,
    OutputClass,
    SubTask,
    Task,
    TaskSource,
    TaskStatus,
    User,
)
from app.ownership import require_owned
from app.realtime import (
    COMMITMENT_COMPLETED,
    COMMITMENT_REOPENED,
    SUBTASK_CREATED,
    SUBTASK_UPDATED,
    TASK_CREATED,
    TASK_DELETED,
    TASK_UPDATED,
    TASKS_IMPORTED,
    TASKS_REORDERED,
    emit_to_user,
)
from app.schemas import (
    AgendaItemResponse,
    AgendaPositionRequest,
    AwaitingDetailResponse,
    AwaitingFollowUp,
    AwaitingHistoryEvent,
    BulkImportError,
    BulkImportRequest,
    BulkImportResponse,
    CreateSubTaskRequest,
    CreateTaskRequest,
    NestTaskRequest,
    ReorderAgendaRequest,
    ReorderTasksRequest,
    SubTaskResponse,
    SuccessResponse,
    TaskResponse,
    UpdateSubTaskRequest,
    UpdateTaskRequest,
)
from app.services.detection.completion_service import (
    apply_completion,
    apply_reopen,
    is_within_undo_window,
)

logger = structlog.get_logger()
router = APIRouter()


# Awaiting/blocker metadata fields stored inside Task.flags JSONB.
# Kept separate from first-class columns to avoid a migration.
_AWAITING_FLAG_KEYS = ("pendingSince", "blocker", "awaitingParty")


# ── Manual agenda ordering helpers ──────────────────────────────────────────
# The agenda = a user's active root tasks (parentId NULL, not completed) with a
# non-NULL agendaOrder. Inserts RENUMBER the whole agenda to a contiguous 1..N so
# the stored agendaOrder always equals the displayed rank — "position K" lands at
# visual position K and gaps from completions/nesting never drift the numbering.

def clamp_agenda_position(position: int, existing_count: int) -> int:
    """Clamp a requested 1-based insert position to [1, existing_count+1].
    Pure (no DB) so it's unit-testable. existing_count excludes the task being
    inserted/moved."""
    return max(1, min(int(position), existing_count + 1))


AGENDA_LANE_MINE = "mine"
AGENDA_LANE_WOO = "woo"


def agenda_lane(task_status: Optional[TaskStatus]) -> str:
    """Which ranked lane a root task's agendaOrder belongs to. Two independent lanes
    share the column: pending (waiting on others) tasks are ranked among pending roots,
    everything else among non-pending roots. Pure so it's unit-testable."""
    return AGENDA_LANE_WOO if task_status == TaskStatus.pending else AGENDA_LANE_MINE


def agenda_order_after_status_change(
    old_status: Optional[TaskStatus], new_status: Optional[TaskStatus], agenda_order: Optional[int]
) -> Optional[int]:
    """A task that changes lane (pending <-> not) drops its rank: the old number means
    nothing in the other lane, and keeping it would collide with that lane's ranks. It
    lands unplaced there (mine: the To-sort queue; WOO: after the placed cards) — the
    same rule the people/hand-off endpoints already apply. Completion keeps the rank so
    reopening restores the position."""
    if TaskStatus.completed in (old_status, new_status):
        return agenda_order
    if agenda_lane(old_status) != agenda_lane(new_status):
        return None
    return agenda_order


def _agenda_base_query(db: Session, user_id, lane: str = AGENDA_LANE_MINE):
    """Active root tasks that carry an agenda order in one lane (the ordered agenda).

    Completed tasks are never ranked. The default "mine" lane excludes pending —
    pending (awaiting) tasks are ranked in their own "woo" lane, so the mine # is
    identical across surfaces (dashboard `status !== 'pending'` filter, overlay wheel)."""
    lane_filter = (
        Task.status == TaskStatus.pending if lane == AGENDA_LANE_WOO
        else Task.status != TaskStatus.pending
    )
    return db.query(Task).filter(
        Task.userId == user_id,
        Task.parentId.is_(None),
        Task.status != TaskStatus.completed,
        lane_filter,
        Task.agendaOrder.isnot(None),
    )


def place_task_at_agenda_rank(db: Session, user_id, task: Task, rank: int) -> int:
    """Place `task` at 1-based agenda rank K among the user's active root tasks in
    its lane (`agenda_lane`) and renumber that lane to a contiguous 1..N. Renumbering
    (rather than a sparse +1 shift) keeps agendaOrder == the displayed rank, so 'set
    position K' always lands at visual K. Works for a brand-new task (accept-at-#) and
    for moving an existing one (queue 'set #' / detail panel / WOO card drag)."""
    others = (
        _agenda_base_query(db, user_id, agenda_lane(task.status))
        .filter(Task.id != task.id)
        .order_by(Task.agendaOrder.asc(), Task.createdAt.asc())
        .all()
    )
    k = clamp_agenda_position(rank, len(others))
    ordered = others[: k - 1] + [task] + others[k - 1:]
    for i, t in enumerate(ordered):
        t.agendaOrder = i + 1
    return k


def effective_default_due_days(user: User) -> Optional[int]:
    """Resolve a user's default-due offset for waiting-ons to a concrete day count.

    Stored `User.waitingOnDefaultDueDays` convention: NULL = unset → default 7;
    0 (or negative) = off → returns None (no default / "N/A"); N>0 = N days.
    """
    raw = getattr(user, "waitingOnDefaultDueDays", None)
    if raw is None:
        return 7
    return raw if raw > 0 else None


def _hydrate_awaiting_fields(task: Task, resp: TaskResponse) -> None:
    """Copy awaiting/blocker metadata from Task.flags JSONB onto the response."""
    flags = getattr(task, "flags", None) or {}
    if not isinstance(flags, dict):
        return
    for key in _AWAITING_FLAG_KEYS:
        if key in flags and flags[key] is not None:
            setattr(resp, key, flags[key])


# Leading imperative verbs dropped when condensing a commitment sentence into a
# short "waiting on" action (e.g. "Send signed invoice" -> "signed invoice").
_ACTION_LEAD_VERBS = (
    "send", "resend", "share", "provide", "deliver", "submit", "return", "sign",
    "complete", "confirm", "review", "prepare", "forward", "reply", "respond",
    "schedule", "book", "arrange", "finalize", "finalise", "update", "issue",
    "pay", "approve", "set up", "setup", "follow up", "followup", "give", "get",
)


def _short_action(text: Optional[str], who: Optional[str] = None) -> str:
    """Condense a commitment sentence into a short object phrase for the awaiting row.

    "Send signed exhibitor invoice by Friday" -> "signed exhibitor invoice".
    Deterministic (no LLM); returns "" when nothing usable remains.
    """
    s = (text or "").strip()
    if not s:
        return ""
    # Drop a trailing deadline clause: "by Friday", "by 7/7", "before EOD", "due Monday".
    s = re.sub(
        r"\s*[,;]?\s*\b(by|before|due(?:\s+by)?|no later than|nlt)\b\s+\S.*$",
        "", s, flags=re.IGNORECASE,
    )
    # Drop a leading counterparty name ("Erhan to send X" -> "to send X").
    if who:
        s = re.sub(rf"^\s*{re.escape(who)}\b[\s:,\-–]*", "", s, flags=re.IGNORECASE)
    # Drop a leading modal/connective ("to send" / "will send" -> "send").
    s = re.sub(
        r"^\s*(to|will|would|should|needs?\s+to|is\s+going\s+to|has\s+to|must)\s+",
        "", s, flags=re.IGNORECASE,
    )
    # Drop a single leading imperative verb, keeping its object.
    verb_re = r"^\s*(" + "|".join(_ACTION_LEAD_VERBS) + r")\b\s+"
    s = re.sub(verb_re, "", s, flags=re.IGNORECASE)
    return s.strip(" .,:;-–")


def _derive_blocker(
    counterparty_name: Optional[str],
    description: Optional[str],
    set_at: Optional[datetime],
) -> Optional[dict]:
    """Synthesize a blocker (who + short 'what') from a linked commitment.

    Non-persistent — fills the awaiting-row "External party"/"what you're waiting on"
    placeholders when a detected commitment has no manually-set blocker. A user edit
    later writes a real blocker to Task.flags, which takes precedence via
    _hydrate_awaiting_fields (this only runs when resp.blocker is still empty).
    """
    who = (counterparty_name or "").strip()
    what = _short_action(description, who) or (description or "").strip()
    if not who and not what:
        return None
    initials = "".join(w[0] for w in who.split()).upper()[:2] if who else None
    stamp = set_at or datetime.now(timezone.utc)
    return {
        "text": what,
        "personName": who or None,
        "personInitials": initials,
        "setAt": stamp.isoformat(),
    }


# Who did it — colours the dot in the v14 Activity list (rollout 06). None = system.
_EVENT_ACTOR = {
    "human_action": "you",
    "follow_up_sent": "you",
    "follow_up_draft_generated": "you",
    "completion_manual": "you",
    "completion_undo": "you",
    "manual_follow_up_detected": "you",
    "dependency_closed": "them",
    "counterparty_record_updated": "them",
}


def _event_to_history_text(evt_type: str, payload: dict) -> Optional[str]:
    """Map a CommitmentEventLog entry to a human-readable PROJECT HISTORY line.

    Returns None for internal/noisy event types so they're skipped.
    """
    payload = payload or {}
    if evt_type == "detected":
        # v14 Activity has no "Detected" entry — creation is implied.
        return None if settings.ENABLE_UI_V14 else "Commitment detected"
    if evt_type == "counterparty_record_new":
        return None if settings.ENABLE_UI_V14 else "Counterparty commitment recorded"
    if evt_type == "human_action":
        # Rollout 06 who-strip actions (PATCH /people); accept/dismiss stay silent.
        action = payload.get("action")
        who = payload.get("to") or "someone"
        if action == "hand_off":
            return f"Handed off to {who}"
        if action == "take_back":
            return "Taken back — yours again"
        if action == "holder_changed":
            return f"Holder changed to {who}"
        if action == "owner_changed":
            return f"Owner changed to {who}"
        return None
    if evt_type == "completion_undo":
        return "Reopened"
    if evt_type == "follow_up_draft_generated":
        return "Follow-up draft prepared"
    if evt_type == "follow_up_sent":
        n = payload.get("prior_follow_up_count")
        try:
            return f"Follow-up #{int(n) + 1} sent"
        except (TypeError, ValueError):
            return "Follow-up sent"
    if evt_type == "manual_follow_up_detected":
        return "Manual follow-up detected"
    if evt_type == "follow_up_failed":
        return "Follow-up went unanswered"
    if evt_type == "escalated":
        return "Escalated"
    if evt_type == "status_changed":
        new = payload.get("new_status") or payload.get("new_state")
        return f"Status changed to {new}" if new else "Status changed"
    if evt_type in ("completion_manual", "completion_auto_closed"):
        return "Commitment completed"
    if evt_type == "dependency_closed":
        return "Counterparty dependency closed"
    if evt_type == "counterparty_record_updated":
        if payload.get("meaningful") is False:
            return None
        diff = payload.get("diff") or {}
        if "due_date" in diff:
            return f"Due date updated to {diff['due_date'].get('after')}"
        if "owner" in diff:
            return f"Owner updated to {diff['owner'].get('after')}"
        if "description" in diff:
            return "Commitment details updated"
        return "Commitment updated"
    return None


@router.get("/", response_model=List[TaskResponse])
async def get_tasks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get all tasks for current user.

    Args:
        current_user: Authenticated user
        db: Database session

    Returns:
        List of tasks with subtasks
    """
    rows = (
        db.query(Task, EmailProcessed)
        .outerjoin(EmailProcessed, (EmailProcessed.emailId == Task.sourceId) & (EmailProcessed.userId == Task.userId))
        .filter(Task.userId == current_user.id)
        .order_by(Task.position.asc(), Task.createdAt.desc())
        .all()
    )

    # Batch-hydrate follow-up state for pending (awaiting) tasks so the awaiting
    # view can pick row actions (Escalate / Send / Follow up) without N+1 calls.
    pending_commitment_ids = [
        task.commitmentId for task, _ in rows
        if task.status == TaskStatus.pending and task.commitmentId
    ]
    followup_counts: dict = {}
    draft_ready_ids: set = set()
    commitment_meta: dict = {}  # cid -> (counterpartyName, description) for blocker fallback
    merge_key_by_cid: dict = {}  # cid -> mergeKey (waiting-on merge compatibility bucket)
    inferred_due_by_cid: dict = {}  # cid -> soft "estimated" due date (per-user default)
    composition_by_cid: dict = {}  # cid -> (compositionOrigin, atomicRecord) for WOO subtasks
    if pending_commitment_ids:
        # Rows needing an inferred due date: counterparty commitments with NO explicit
        # deadline. Collect createdAt to compute createdAt + the user's default offset.
        _needs_inferred: list = []  # (cid, createdAt)
        for cid, count, cname, cdesc, oclass, cemail, ccreated, cdeadlines, cctx, corigin, catomic in (
            db.query(
                Commitment.id, Commitment.priorFollowUpCount,
                Commitment.counterpartyName, Commitment.description,
                Commitment.outputClass, Commitment.counterpartyEmailOrDomain,
                Commitment.createdAt, Commitment.deadlines, Commitment.primaryContextId,
                Commitment.compositionOrigin, Commitment.atomicRecord,
            )
            .filter(Commitment.id.in_(pending_commitment_ids))
            .all()
        ):
            followup_counts[cid] = count or 0
            commitment_meta[cid] = (cname, cdesc)
            # Composition subtasks — expose the composed/merged constituents so the Awaiting
            # view + detail panel can render "one WOO covering N sub-actions".
            composition_by_cid[cid] = (
                corigin.value if corigin else None,
                catomic if isinstance(catomic, list) else None,
            )
            # mergeKey — the waiting-on merge (POST /merge-waiting-on) only combines
            # COUNTERPARTY rows that share the same counterparty. Expose that bucket so the
            # Awaiting view can grey out incompatible cards (no invalid selection → no 400).
            # None = not mergeable (user commitment, or no counterparty resolved).
            if oclass == OutputClass.counterparty_commitment:
                merge_key_by_cid[cid] = ((cemail or cname) or "").strip().lower() or None
                explicit = (cdeadlines or {}).get("explicit_deadline") if isinstance(cdeadlines, dict) else None
                if not explicit and ccreated is not None:
                    _needs_inferred.append((cid, ccreated))

        # Soft "estimated" due = createdAt + the user's default offset (calendar days).
        # None = the user turned the default off ("N/A") → no estimate shown.
        if _needs_inferred:
            from datetime import timedelta
            _default_days = effective_default_due_days(current_user)
            if _default_days is not None:
                for cid, ccreated in _needs_inferred:
                    base = ccreated if ccreated.tzinfo else ccreated.replace(tzinfo=timezone.utc)
                    inferred_due_by_cid[cid] = base + timedelta(days=_default_days)
        from app.services.followup.followup_service import active_drafts_query
        draft_ready_ids = {
            cid
            for (cid,) in (
                active_drafts_query(db, current_user.id)
                .filter(FollowupDraft.leadCommitmentId.in_(pending_commitment_ids))
                .with_entities(FollowupDraft.leadCommitmentId)
                .all()
            )
        }

    out: List[TaskResponse] = []
    for task, email in rows:
        resp = TaskResponse.model_validate(task)
        if email is not None:
            resp.sourceThreadId = email.threadId
            resp.sourceSender = email.from_
            resp.sourceSubject = email.subject
        _hydrate_awaiting_fields(task, resp)
        if task.status == TaskStatus.pending:
            resp.followUpsSent = followup_counts.get(task.commitmentId, 0)
            resp.followUpDraftReady = task.commitmentId in draft_ready_ids
            resp.mergeKey = merge_key_by_cid.get(task.commitmentId)
            _comp = composition_by_cid.get(task.commitmentId)
            if _comp:
                resp.compositionOrigin, resp.atomicRecord = _comp
            # Soft estimated due date — only when there's no explicit dueDate.
            if resp.dueDate is None:
                resp.inferredDueDate = inferred_due_by_cid.get(task.commitmentId)
            # Fill "External party"/"what you're waiting on" from the linked
            # commitment when the user hasn't manually set a blocker.
            if resp.blocker is None and task.commitmentId in commitment_meta:
                cname, cdesc = commitment_meta[task.commitmentId]
                resp.blocker = _derive_blocker(cname, cdesc, task.createdAt)
        out.append(resp)
    return out


@router.get("/agenda", response_model=List[AgendaItemResponse])
async def get_agenda(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lean ordered agenda (active root tasks with an agenda position), asc by
    agendaOrder. Feeds the Gmail overlay reorder wheel. Declared BEFORE
    GET /{task_id} so '/agenda' isn't captured as a task id."""
    rows = _agenda_base_query(db, current_user.id).order_by(
        Task.agendaOrder.asc(), Task.createdAt.desc()
    ).all()
    return [
        AgendaItemResponse(id=t.id, title=t.title, agendaOrder=t.agendaOrder, dealName=None)
        for t in rows
    ]


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Get a specific task by ID.

    Args:
        task_id: Task ID
        current_user: Authenticated user
        db: Database session

    Returns:
        Task with subtasks

    Raises:
        HTTPException: If task not found
    """
    row = (
        db.query(Task, EmailProcessed)
        .outerjoin(EmailProcessed, (EmailProcessed.emailId == Task.sourceId) & (EmailProcessed.userId == Task.userId))
        .filter(Task.id == task_id, Task.userId == current_user.id)
        .first()
    )

    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )

    task, email = row
    resp = TaskResponse.model_validate(task)
    if email is not None:
        resp.sourceThreadId = email.threadId
        resp.sourceSender = email.from_
        resp.sourceSubject = email.subject
    _hydrate_awaiting_fields(task, resp)
    if resp.blocker is None and task.status == TaskStatus.pending and task.commitmentId:
        c = (
            db.query(Commitment.counterpartyName, Commitment.description)
            .filter(Commitment.id == task.commitmentId)
            .first()
        )
        if c is not None:
            resp.blocker = _derive_blocker(c[0], c[1], task.createdAt)
    return resp


def _parse_iso(value) -> Optional[datetime]:
    """Best-effort ISO-8601 string → tz-aware datetime (handles trailing 'Z')."""
    dt: Optional[datetime] = None
    if isinstance(value, datetime):
        dt = value
    elif value and isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt is not None and dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@router.get("/{task_id}/awaiting-detail", response_model=AwaitingDetailResponse)
async def get_awaiting_detail(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Composite data for the awaiting (paused) task sidebar: project history,
    follow-up emails, escalations placeholder, and follow-up state.

    History/follow-ups come from the linked commitment (Task.commitmentId →
    CommitmentEventLog + FollowupDraft). Tasks without a commitment get a
    minimal timeline synthesized from createdAt + the pause blocker in flags.
    Max 4 queries; no per-event lookups.
    """
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id,
    ).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    # Internal accumulation as (datetime, text) so mixed sources sort correctly.
    timeline: List[tuple] = []
    follow_ups: List[AwaitingFollowUp] = []
    follow_ups_sent = 0
    draft_ready = False
    is_snoozed = False  # latest follow_up_snoozed not yet cancelled by a wake/send

    if task.commitmentId:
        events = (
            db.query(CommitmentEventLog)
            .filter(
                CommitmentEventLog.commitmentId == task.commitmentId,
                CommitmentEventLog.userId == current_user.id,
            )
            .order_by(CommitmentEventLog.createdAt.asc())
            .all()
        )
        for e in events:
            evt_type = e.eventType.value if e.eventType else ""
            text = _event_to_history_text(evt_type, e.payload or {})
            if text:
                timeline.append((e.createdAt, text, _EVENT_ACTOR.get(evt_type)))
            # Track snooze state (events are ascending → last write wins).
            if evt_type == "follow_up_snoozed":
                is_snoozed = True
            elif evt_type in ("follow_up_snooze_woke", "follow_up_sent"):
                is_snoozed = False

        # NOTE: dependencyIds bundling not traversed yet — leadCommitmentId covers
        # the common case; a JSONB containment query can be added later if needed.
        drafts = (
            db.query(FollowupDraft)
            .filter(
                FollowupDraft.userId == current_user.id,
                FollowupDraft.leadCommitmentId == task.commitmentId,
                FollowupDraft.status.in_([
                    FollowupDraftStatus.sent,
                    FollowupDraftStatus.ready,
                    FollowupDraftStatus.awaiting_mark_sent,
                ]),
            )
            .order_by(FollowupDraft.generatedAt.asc())
            .all()
        )
        # An active (unsent) draft counts only while its lead — this commitment — is current:
        # the same rule as the lists (`followup_service.active_drafts_query`).
        from app.services.intelligence.dependency_status import is_current
        lead_row = db.query(Commitment).filter(
            Commitment.id == task.commitmentId, Commitment.userId == current_user.id,
        ).first()
        lead_current = lead_row is not None and is_current(lead_row)
        for d in drafts:
            is_sent = d.status == FollowupDraftStatus.sent
            if not is_sent and not lead_current:
                continue
            when = d.sentAt if is_sent else d.generatedAt
            follow_ups.append(AwaitingFollowUp(
                date=when.isoformat() if when else "",
                status="sent" if is_sent else "drafted",
                subject=d.subject,
                body=d.body,
            ))
            if is_sent:
                follow_ups_sent += 1
            else:
                draft_ready = True

        commitment = db.query(Commitment).filter(
            Commitment.id == task.commitmentId,
            Commitment.userId == current_user.id,
        ).first()
        if commitment:
            # priorFollowUpCount also counts manual follow-ups detected outside drafts.
            follow_ups_sent = max(follow_ups_sent, commitment.priorFollowUpCount or 0)

    # Snoozed-until: only when the latest snooze is still active AND the clock is still
    # in the future (distinguishes a user snooze from a normal 3/5/7 cadence cooldown).
    snoozed_until = None
    if is_snoozed and task.commitmentId and commitment and commitment.nextFollowUpAt:
        nfa = commitment.nextFollowUpAt
        if nfa.tzinfo is None:
            nfa = nfa.replace(tzinfo=timezone.utc)
        if nfa > datetime.now(timezone.utc):
            snoozed_until = nfa

    # Pause event from Task.flags (applies to both linked and manual tasks).
    flags = task.flags if isinstance(task.flags, dict) else {}
    blocker = flags.get("blocker") or {}
    pause_at = _parse_iso(blocker.get("setAt")) or _parse_iso(flags.get("pendingSince"))
    if pause_at:
        who = blocker.get("personName") or blocker.get("text") or "counterparty"
        timeline.append((pause_at, f"Paused — waiting on {who}", "you"))

    if not timeline and task.createdAt:
        timeline.append((task.createdAt, "Task created", None))

    _epoch = datetime.min.replace(tzinfo=timezone.utc)
    timeline.sort(key=lambda t: _parse_iso(t[0]) or _epoch)
    history = [
        AwaitingHistoryEvent(date=dt.isoformat() if dt else "", text=text, actor=actor)
        for dt, text, actor in timeline
    ]

    return AwaitingDetailResponse(
        taskId=task.id,
        history=history,
        followUps=follow_ups,
        escalations=[],  # escalation data intentionally empty until the feature ships
        followUpsSent=follow_ups_sent,
        followUpDraftReady=draft_ready,
        followUpSnoozedUntil=snoozed_until,
    )


@router.post("/", response_model=TaskResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    task_data: CreateTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Create a new task.

    Args:
        task_data: Task creation data
        current_user: Authenticated user
        db: Database session

    Returns:
        Created task with subtasks
    """
    require_owned(db, Task, task_data.parentId, current_user.id, "Parent task")

    # Get max position for the task's status
    max_position_result = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.status == (task_data.status or TaskStatus.not_categorized)
    ).order_by(desc(Task.position)).first()

    max_position = max_position_result.position if max_position_result else 0

    # Create task
    task = Task(
        userId=current_user.id,
        title=task_data.title,
        description=task_data.description,
        priority=task_data.priority,
        status=task_data.status or TaskStatus.not_categorized,
        estimatedMinutes=task_data.estimatedMinutes,
        dueDate=task_data.dueDate,
        reminderDate=task_data.reminderDate,
        source=task_data.source,
        sourceRef=task_data.sourceRef,
        sourceId=task_data.sourceId,
        notes=task_data.notes,
        dealId=task_data.dealId,
        dealValue=task_data.dealValue,
        dealStage=task_data.dealStage,
        category=task_data.category,
        position=max_position + 1,
        parentId=task_data.parentId,
    )
    db.add(task)
    db.flush()

    # Create subtasks if provided
    if task_data.subtasks:
        for subtask_data in task_data.subtasks:
            subtask = SubTask(
                taskId=task.id,
                title=subtask_data.title,
                completed=False
            )
            db.add(subtask)

    db.commit()
    db.refresh(task)

    # Record telemetry
    telemetry = ExecutionTelemetry(
        userId=current_user.id,
        taskId=task.id,
        action="created",
        estimatedMinutes=task.estimatedMinutes,
        priority=task.priority,
        status=task.status
    )
    db.add(telemetry)
    db.commit()

    # Emit Socket.IO event
    task_response = TaskResponse.model_validate(task)
    await emit_to_user(str(current_user.id), TASK_CREATED, task_response.model_dump(mode='json'))

    logger.info("Task created", task_id=str(task.id), user_id=str(current_user.id))

    return task_response


@router.post("/import", response_model=BulkImportResponse, status_code=status.HTTP_201_CREATED)
async def import_tasks(
    payload: BulkImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Bulk-create tasks from a parsed CSV.

    The frontend parses and normalizes the CSV client-side, then POSTs JSON rows here.
    All rows are stamped with source=csv_import. No AI pipeline runs.
    """
    if not payload.rows:
        return BulkImportResponse(imported=0, skipped=0, errors=[], taskIds=[])

    platform = payload.sourcePlatform or "csv"
    source_ref = f"CSV import ({platform})"

    # Compute starting position once to avoid N queries.
    max_position_row = (
        db.query(Task)
        .filter(
            Task.userId == current_user.id,
            Task.status == TaskStatus.not_categorized,
        )
        .order_by(desc(Task.position))
        .first()
    )
    next_position = (max_position_row.position if max_position_row else 0) + 1

    imported_ids: List[str] = []
    errors: List[BulkImportError] = []
    now_utc = datetime.now(timezone.utc)

    for idx, row in enumerate(payload.rows):
        try:
            if not row.title or not row.title.strip():
                errors.append(BulkImportError(row=idx, error="missing title"))
                continue

            target_status = row.status or TaskStatus.not_categorized
            completed_at = now_utc if target_status == TaskStatus.completed else None

            task = Task(
                userId=current_user.id,
                title=row.title.strip()[:500],
                description=row.description,
                priority=row.priority if row.priority is not None else 50,
                status=target_status,
                dueDate=row.dueDate,
                notes=row.notes,
                source=TaskSource.csv_import,
                sourceRef=row.sourceRef or source_ref,
                position=next_position,
                completedAt=completed_at,
            )
            db.add(task)
            db.flush()
            imported_ids.append(str(task.id))
            next_position += 1
        except Exception as e:  # noqa: BLE001 - we want to log & continue
            logger.warning(
                "Bulk import row failed",
                user_id=str(current_user.id),
                row_index=idx,
                error=str(e),
            )
            errors.append(BulkImportError(row=idx, error=str(e)[:200]))
            db.rollback()
            # Restart the session for subsequent rows
            db.flush()

    # Single telemetry entry for the whole batch
    telemetry = ExecutionTelemetry(
        userId=current_user.id,
        taskId=None,
        action="bulk_imported",
        estimatedMinutes=None,
        priority=None,
        status=None,
    )
    db.add(telemetry)
    db.commit()

    imported = len(imported_ids)
    skipped = len(errors)

    await emit_to_user(
        str(current_user.id),
        TASKS_IMPORTED,
        {"imported": imported, "skipped": skipped, "platform": platform},
    )

    logger.info(
        "Bulk CSV import complete",
        user_id=str(current_user.id),
        platform=platform,
        imported=imported,
        skipped=skipped,
    )

    return BulkImportResponse(
        imported=imported,
        skipped=skipped,
        errors=errors,
        taskIds=imported_ids,
    )


@router.patch("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: UUID,
    task_data: UpdateTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Update a task.

    Args:
        task_id: Task ID
        task_data: Task update data
        current_user: Authenticated user
        db: Database session

    Returns:
        Updated task

    Raises:
        HTTPException: If task not found
    """
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id
    ).first()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )

    # Awaiting/blocker metadata is persisted in Task.flags JSONB rather than
    # dedicated columns. Serialize via mode='json' so datetimes become ISO strings
    # safe for JSONB storage.
    awaiting_json = task_data.model_dump(
        include=set(_AWAITING_FLAG_KEYS), exclude_unset=True, mode='json'
    )
    if awaiting_json:
        existing_flags = (dict(task.flags) if isinstance(task.flags, dict) else {})
        for k, v in awaiting_json.items():
            if v is None:
                existing_flags.pop(k, None)
            else:
                existing_flags[k] = v
        task.flags = existing_flags

    # Update remaining first-class column fields (datetimes left as Python objects).
    update_data = task_data.model_dump(exclude_unset=True, exclude=set(_AWAITING_FLAG_KEYS))
    require_owned(db, Task, update_data.get("parentId"), current_user.id, "Parent task")
    old_status = task.status
    for field, value in update_data.items():
        setattr(task, field, value)
    if "status" in update_data and "agendaOrder" not in update_data:
        task.agendaOrder = agenda_order_after_status_change(old_status, task.status, task.agendaOrder)

    db.commit()
    db.refresh(task)

    # Record telemetry
    telemetry = ExecutionTelemetry(
        userId=current_user.id,
        taskId=task.id,
        action="updated",
        estimatedMinutes=task.estimatedMinutes,
        priority=task.priority,
        status=task.status
    )
    db.add(telemetry)
    db.commit()

    # Emit Socket.IO event
    task_response = TaskResponse.model_validate(task)
    _hydrate_awaiting_fields(task, task_response)
    await emit_to_user(str(current_user.id), TASK_UPDATED, task_response.model_dump(mode='json'))

    logger.info("Task updated", task_id=str(task.id), user_id=str(current_user.id))

    return task_response


@router.post("/{task_id}/complete", response_model=TaskResponse)
async def toggle_complete_task(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Toggle task completion status.

    Args:
        task_id: Task ID
        current_user: Authenticated user
        db: Database session

    Returns:
        Updated task

    Raises:
        HTTPException: If task not found
    """
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id
    ).first()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )

    # Toggle completion
    from datetime import datetime, timezone
    was_completed = task.status == TaskStatus.completed

    # Remember the prior status in flags so undo restores e.g. an
    # awaiting/pending task back to pending — not to not_categorized.
    flags = (dict(task.flags) if isinstance(task.flags, dict) else {})
    cascaded_commitment_id = None
    cascaded_undo_until = None

    if was_completed:
        prev = flags.pop("prevStatus", None)
        flags.pop("closedByCommitment", None)  # cleared by reverse cascade below
        restored: TaskStatus
        if prev:
            try:
                restored = TaskStatus(prev)
            except ValueError:
                restored = TaskStatus.not_categorized
        else:
            restored = TaskStatus.not_categorized
        task.status = restored
        task.completedAt = None
        task.flags = flags
        action = "uncompleted"

        # Reverse cascade: if this task was linked to a commitment AND the
        # commitment is currently completed within its undo window, reopen
        # it too. Skip when outside the window — the commitment is sealed.
        if task.commitmentId is not None:
            commitment = db.query(Commitment).filter(
                Commitment.id == task.commitmentId,
                Commitment.userId == current_user.id,
            ).first()
            if (commitment is not None
                    and commitment.status == CommitmentStatus.completed
                    and is_within_undo_window(commitment)):
                try:
                    if commitment.outputClass == OutputClass.counterparty_commitment:
                        # A dependency's undo lives in the closure state machine (undo count,
                        # engagement state, closure_undone event), not in the user-commitment reopen.
                        from app.services.detection import counterparty_closure_service as closure
                        closure.reopen_counterparty_closure(db, record=commitment, actor=current_user.email)
                    else:
                        apply_reopen(
                            db, commitment=commitment, actor=current_user.email,
                            cascade_to_task=False,  # task already uncompleted above
                        )
                    cascaded_commitment_id = str(commitment.id)
                except ValueError:
                    pass
    else:
        flags["prevStatus"] = task.status.value
        task.flags = flags
        task.status = TaskStatus.completed
        task.completedAt = datetime.now(timezone.utc)
        action = "completed"

        # Forward cascade: completing a task closes its source commitment
        # via the task_cascade channel. Only fires for tasks that came from
        # a detected commitment (commitmentId set) AND when that commitment
        # is still open. Pass cascade_to_task=False because we already set
        # task state above; the service would otherwise overwrite our flags.
        if task.commitmentId is not None:
            commitment = db.query(Commitment).filter(
                Commitment.id == task.commitmentId,
                Commitment.userId == current_user.id,
            ).first()
            if (commitment is not None
                    and commitment.status != CommitmentStatus.completed):
                _, undo_deadline = apply_completion(
                    db,
                    commitment=commitment,
                    channel=ClosureChannel.task_cascade,
                    actor=current_user.email,
                    cascade_to_task=False,  # we already set task fields above
                )
                # Mark the task as closed by this commitment so a later reopen of the
                # commitment (undo, counterparty reopen) restores the task as well.
                task.flags = {**flags, "closedByCommitment": str(commitment.id)}
                cascaded_commitment_id = str(commitment.id)
                cascaded_undo_until = undo_deadline

    db.commit()
    db.refresh(task)

    # Record telemetry
    telemetry = ExecutionTelemetry(
        userId=current_user.id,
        taskId=task.id,
        action=action,
        estimatedMinutes=task.estimatedMinutes,
        priority=task.priority,
        status=task.status
    )
    db.add(telemetry)
    db.commit()

    # Emit Socket.IO event
    task_response = TaskResponse.model_validate(task)
    _hydrate_awaiting_fields(task, task_response)
    await emit_to_user(str(current_user.id), TASK_UPDATED, task_response.model_dump(mode='json'))

    # Emit cascaded commitment events so the sidebar/dashboard reflect the
    # closure (or reopen) without a manual refetch. Fire-and-forget; a stray
    # emit failure must not 500 the task PATCH.
    if cascaded_commitment_id is not None:
        try:
            if action == "completed":
                await emit_to_user(str(current_user.id), COMMITMENT_COMPLETED, {
                    "id": cascaded_commitment_id,
                    "channel": ClosureChannel.task_cascade.value,
                    "undoUntil": cascaded_undo_until.isoformat() if cascaded_undo_until else None,
                })
            else:
                await emit_to_user(str(current_user.id), COMMITMENT_REOPENED, {
                    "id": cascaded_commitment_id,
                    "reason": "task_uncompleted",
                })
        except Exception:
            pass

    logger.info("Task completion toggled", task_id=str(task.id), status=task.status.value, user_id=str(current_user.id))

    return task_response


@router.post("/reorder", response_model=SuccessResponse)
async def reorder_tasks(
    reorder_data: ReorderTasksRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Reorder tasks.

    Args:
        reorder_data: Task reordering data
        current_user: Authenticated user
        db: Database session

    Returns:
        Success response

    Raises:
        HTTPException: If validation fails
    """
    if not isinstance(reorder_data.taskIds, list):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="taskIds must be an array"
        )

    # Update positions — either top-level (position) or children (childPosition).
    # One SELECT ... IN for the whole list (was one SELECT per id); the flush
    # batches the UPDATEs.
    tasks_by_id = {}
    if reorder_data.taskIds:
        tasks_by_id = {
            str(t.id): t for t in db.query(Task).filter(
                Task.id.in_(reorder_data.taskIds),
                Task.userId == current_user.id,
            ).all()
        }
    for index, task_id in enumerate(reorder_data.taskIds):
        task = tasks_by_id.get(str(task_id))
        if task:
            if reorder_data.parentId:
                task.childPosition = index
            else:
                task.position = index
            if reorder_data.status:
                task.status = reorder_data.status

    db.commit()

    # Emit Socket.IO event
    await emit_to_user(
        str(current_user.id),
        TASKS_REORDERED,
        {
            "taskIds": reorder_data.taskIds,
            "status": reorder_data.status.value if reorder_data.status else None
        }
    )

    logger.info("Tasks reordered", count=len(reorder_data.taskIds), user_id=str(current_user.id))

    return SuccessResponse()


@router.post("/reorder-agenda", response_model=SuccessResponse)
async def reorder_agenda(
    data: ReorderAgendaRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Renumber the whole agenda: agendaOrder = index+1 for each id, in order.
    Used by the dashboard drag-reorder and when dropping a queued task into the
    agenda. Any previously-unordered id included here becomes ordered."""
    if not isinstance(data.orderedTaskIds, list):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="orderedTaskIds must be an array")

    # Single UPDATE ... SET agendaOrder = CASE id ... END (was one UPDATE per id).
    # Dict keeps the old sequential semantics for a duplicated id: last occurrence wins.
    if data.orderedTaskIds:
        positions = {task_id: index + 1 for index, task_id in enumerate(data.orderedTaskIds)}
        order_case = case(
            *[(Task.id == task_id, position) for task_id, position in positions.items()],
            else_=Task.agendaOrder,
        )
        db.query(Task).filter(
            Task.id.in_(data.orderedTaskIds),
            Task.userId == current_user.id,
        ).update({Task.agendaOrder: order_case}, synchronize_session=False)

    db.commit()
    await emit_to_user(str(current_user.id), TASKS_REORDERED, {"agenda": data.orderedTaskIds})
    logger.info("Agenda reordered", count=len(data.orderedTaskIds), user_id=str(current_user.id))
    return SuccessResponse()


@router.post("/{task_id}/agenda-position", response_model=TaskResponse)
async def set_agenda_position(
    task_id: UUID,
    data: AgendaPositionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Insert/move a single task to 1-based agenda position K (shifts others >= K).
    Used by the dashboard "to order" queue's "set #" action."""
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id,
    ).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    k = place_task_at_agenda_rank(db, current_user.id, task, data.position)
    db.commit()
    db.refresh(task)
    await emit_to_user(str(current_user.id), TASKS_REORDERED, {"taskId": str(task.id), "agendaOrder": k})
    return TaskResponse.model_validate(task)


@router.patch("/{task_id}/nest", response_model=TaskResponse)
async def nest_task(
    task_id: UUID,
    body: NestTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Nest a task under a parent or promote it to root."""
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id
    ).first()

    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found")

    if body.parentId:
        parent = db.query(Task).filter(
            Task.id == body.parentId,
            Task.userId == current_user.id
        ).first()
        if not parent:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent task not found")

        # Prevent circular nesting: walk up the parent chain from the new parent
        # and ensure the task being moved is not an ancestor of the new parent
        parent_depth = 0
        cursor = parent
        while cursor.parentId:
            if str(cursor.parentId) == str(task_id):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Circular nesting detected")
            cursor = db.query(Task).filter(Task.id == cursor.parentId).first()
            if not cursor:
                break
            parent_depth += 1

        # Calculate max depth of the subtree being moved
        def get_subtree_depth(t_id, db_session):
            children = db_session.query(Task).filter(Task.parentId == t_id).all()
            if not children:
                return 0
            return 1 + max(get_subtree_depth(c.id, db_session) for c in children)

        subtree_depth = get_subtree_depth(task_id, db)
        # Total depth = parent's depth + 1 (for the task itself) + subtree depth
        total_depth = parent_depth + 1 + subtree_depth

        if total_depth > 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Maximum nesting depth (3) exceeded: would result in depth {total_depth}"
            )

        task.parentId = body.parentId
        task.childPosition = body.childPosition
        # Nested under a parent → it leaves the root agenda. Its displayed "#" now
        # comes from childPosition (position within the parent), so clear the stale
        # root agendaOrder to keep the two numbering scopes clean.
        task.agendaOrder = None
    else:
        # Promote to root — append to the end of its lane so it gets a position.
        last = (
            _agenda_base_query(db, current_user.id, agenda_lane(task.status))
            .filter(Task.id != task.id)
            .order_by(desc(Task.agendaOrder))
            .first()
        )
        task.parentId = None
        task.childPosition = 0
        task.agendaOrder = (last.agendaOrder if last else 0) + 1

    db.commit()
    db.refresh(task)

    task_response = TaskResponse.model_validate(task)
    await emit_to_user(str(current_user.id), TASK_UPDATED, task_response.model_dump(mode='json'))

    logger.info("Task nested", task_id=str(task.id), parent_id=str(body.parentId), user_id=str(current_user.id))

    return task_response


@router.delete("/{task_id}", response_model=SuccessResponse)
async def delete_task(
    task_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Delete a task.

    Args:
        task_id: Task ID
        current_user: Authenticated user
        db: Database session

    Returns:
        Success response

    Raises:
        HTTPException: If task not found
    """
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id
    ).first()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )

    db.delete(task)
    db.commit()

    # Emit Socket.IO event
    await emit_to_user(str(current_user.id), TASK_DELETED, {"id": str(task_id)})

    logger.info("Task deleted", task_id=str(task_id), user_id=str(current_user.id))

    return SuccessResponse()


# Subtask routes
@router.post("/{task_id}/subtasks", response_model=SubTaskResponse, status_code=status.HTTP_201_CREATED)
async def create_subtask(
    task_id: UUID,
    subtask_data: CreateSubTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Create a subtask for a task.

    Args:
        task_id: Task ID
        subtask_data: Subtask creation data
        current_user: Authenticated user
        db: Database session

    Returns:
        Created subtask

    Raises:
        HTTPException: If task not found
    """
    # Verify task belongs to user
    task = db.query(Task).filter(
        Task.id == task_id,
        Task.userId == current_user.id
    ).first()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found"
        )

    # Create subtask
    subtask = SubTask(
        taskId=task_id,
        title=subtask_data.title
    )
    db.add(subtask)
    db.commit()
    db.refresh(subtask)

    # Emit Socket.IO event
    subtask_response = SubTaskResponse.model_validate(subtask)
    await emit_to_user(str(current_user.id), SUBTASK_CREATED, subtask_response.model_dump(mode='json'))

    logger.info("Subtask created", subtask_id=str(subtask.id), task_id=str(task_id), user_id=str(current_user.id))

    return subtask_response


@router.patch("/subtasks/{subtask_id}", response_model=SubTaskResponse)
async def update_subtask(
    subtask_id: UUID,
    subtask_data: UpdateSubTaskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Update a subtask.

    Args:
        subtask_id: Subtask ID
        subtask_data: Subtask update data
        current_user: Authenticated user
        db: Database session

    Returns:
        Updated subtask

    Raises:
        HTTPException: If subtask not found or doesn't belong to user
    """
    # Verify subtask belongs to user's task
    subtask = db.query(SubTask).join(Task).filter(
        SubTask.id == subtask_id,
        Task.userId == current_user.id
    ).first()

    if not subtask:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Subtask not found"
        )

    # Update fields
    update_data = subtask_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(subtask, field, value)

    db.commit()
    db.refresh(subtask)

    # Emit Socket.IO event
    subtask_response = SubTaskResponse.model_validate(subtask)
    await emit_to_user(str(current_user.id), SUBTASK_UPDATED, subtask_response.model_dump(mode='json'))

    logger.info("Subtask updated", subtask_id=str(subtask_id), user_id=str(current_user.id))

    return subtask_response
