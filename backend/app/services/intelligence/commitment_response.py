"""Commitment → CommitmentDisplayResponse derivation.

Centralizes the rules that translate raw `Commitment` rows into the
UI-friendly shape consumed by the React web app, Chrome extension, and
Gmail add-on. Isolated so the bucketing logic is unit-testable.

Rollout 06 (`ENABLE_UI_V14`): `to_display_list` batch-joins everything the v14
card needs — the linked Task (which becomes the source of truth for the editable
fields once it exists), its subtasks, the project (with its due date), the agenda
rank, the source-thread message count and the closing email's thread — and
`to_display_response` derives the who-strip people (holder → owner) from
`outputClass` + the counterparty + the per-card ownership verdict. With the flag
off the new fields stay None and the legacy shape is byte-identical.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, List, Optional
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    Context,
    DealContext,
    EmailProcessed,
    Initiative,
    OutputClass,
    PriorityLevel,
    SignalSourceType,
    Task,
    TaskStatus,
    User,
)
from app.schemas import CommitmentDisplayResponse, PersonRef, SubtaskRef


def _extract_due_date(deadlines: Optional[dict]) -> Optional[datetime]:
    """Pull a parseable datetime from the deadlines JSONB blob."""
    if not deadlines:
        return None
    raw = deadlines.get("explicit_deadline") or deadlines.get("implied_deadline")
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str):
        try:
            # Handle 'Z' suffix; fromisoformat accepts most ISO-8601 forms
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None
    return None


def _ui_source_type(source_type: Optional[SignalSourceType]) -> Optional[str]:
    """Map SignalSourceType enum to the UI's expected 'email' | 'meeting' string."""
    if source_type is None:
        return None
    if source_type == SignalSourceType.email:
        return "email"
    if source_type == SignalSourceType.meeting:
        return "meeting"
    return None


@dataclass
class DisplayExtras:
    """Everything `to_display_list` batch-loads per commitment (all optional)."""
    deal_context: Optional[DealContext] = None
    task: Optional[Task] = None
    agenda_order: Optional[int] = None
    context: Any = None
    subtasks: List[Task] = field(default_factory=list)
    thread_message_count: Optional[int] = None
    closure_thread_id: Optional[str] = None
    me_email: Optional[str] = None
    initiative: Any = None


def is_placeholder_label(label: Optional[str], c: Commitment, context=None) -> bool:
    """A label that is really a person, not a project: the counterparty's name or address, or
    the name of an auto-created context (detection names those after the first counterparty;
    spelling may drift from the row's own counterpartyName). Shared with the architecture
    classifier so the display rule and the re-pointing rule cannot diverge."""
    k = (label or "").strip().lower()
    if not k:
        return False
    if k in {
        (getattr(c, "counterpartyName", None) or "").strip().lower(),
        (getattr(c, "counterpartyEmailOrDomain", None) or "").strip().lower(),
    }:
        return True
    return bool(
        context is not None and getattr(context, "autoCreated", False)
        and k == (getattr(context, "name", None) or "").strip().lower()
    )


def initiative_label(c: Commitment, *, initiative=None, ownership: Optional[dict] = None, context=None) -> Optional[str]:
    """The ONE rule for the row's project / initiative name, used by the panel, the cards and the
    tray alike: the architecture Initiative, else the Gate C project label, else the context name —
    never a person placeholder (an auto-created context is named after the counterparty, and the
    projector copies that name into the Initiative until the classifier names it properly)."""
    for cand in (
        getattr(initiative, "name", None),
        (ownership or {}).get("project_label"),
        getattr(context, "name", None),
    ):
        if cand and not is_placeholder_label(cand, c, context):
            return cand
    return None


def _people(c: Commitment, ownership: dict, me_email: Optional[str]) -> tuple[PersonRef, PersonRef]:
    """Who-strip (spec "Header · who-strip"): hand = holder, shield = owner.

    Yours: holder = you; owner = you unless the per-card ownership verdict names
    somebody else. Waiting-on: holder = the counterparty; owner = you (the gate
    already decided the project is yours) unless the verdict says otherwise.
    """
    me = PersonRef(name=None, email=me_email, isMe=True)
    user_is_owner = ownership.get("user_is_owner")
    project_owner = ownership.get("project_owner")
    other_owner = (
        PersonRef(name=project_owner, email=None, isMe=False)
        if user_is_owner is False and project_owner else None
    )
    owner = other_owner or me
    if getattr(c, "outputClass", None) == OutputClass.counterparty_commitment:
        holder = PersonRef(
            name=getattr(c, "counterpartyName", None),
            email=getattr(c, "counterpartyEmailOrDomain", None),
            isMe=False,
        )
        return holder, owner
    return me, owner


def _owed_to(c: Commitment, me_email: Optional[str]) -> Optional[PersonRef]:
    """UI v4 "Owed to" on your own commitments: who is waiting on you. Read from the user-set
    columns (owedToName / owedToEmail), independent of the Gate C ownership verdict. You by
    default; None on waiting-on rows (there the counterparty holds it and it is owed to you)."""
    if getattr(c, "outputClass", None) == OutputClass.counterparty_commitment:
        return None
    name = getattr(c, "owedToName", None)
    email = getattr(c, "owedToEmail", None)
    if not (name or email):
        return PersonRef(name=None, email=me_email, isMe=True)
    return PersonRef(name=name, email=email, isMe=False)


def to_display_response(
    c: Commitment,
    deal_context: Optional[DealContext] = None,
    task_id: Optional[UUID] = None,
    agenda_order: Optional[int] = None,
    context=None,
    *,
    extras: Optional[DisplayExtras] = None,
) -> CommitmentDisplayResponse:
    """Convert a Commitment row into the UI-friendly response shape.

    `deal_context` (looked up by `c.dealId`) supplies dealName/dealValue/dealStage
    for the extension card; `task_id` is the linked Task created on accept, used
    for deep-linking the extension to the web app; `agenda_order` is the linked
    task's 1-based manual agenda rank (shown in the overlay card, "N/A" when
    absent). All optional so legacy callers and unit fixtures keep working.
    `extras` carries the rollout-06 batch joins (see `to_display_list`).
    """
    x = extras or DisplayExtras()
    deal_context = deal_context or x.deal_context
    context = context if context is not None else x.context
    agenda_order = agenda_order if agenda_order is not None else x.agenda_order
    task = x.task
    if task_id is None and task is not None:
        task_id = task.id

    # Priority scoring removed — these are the constants the old bucketing
    # produced for unscored rows, kept because both frontends declare the
    # derived fields as required.
    suggested_priority = 50
    priority_level, suggested_status = PriorityLevel.P2, TaskStatus.pending
    estimated = c.estimatedMinutes if c.estimatedMinutes else 15

    # ⓘ project/owner block: the verdict stored on THIS card (Commitment.ownership), never
    # the context's per-counterparty cache slot. `context` still supplies contextName.
    from app.services.detection.ownership_cache import ownership_for_commitment
    ownership = ownership_for_commitment(c) or {}
    user_is_owner = ownership.get("user_is_owner")

    resp = CommitmentDisplayResponse(
        id=c.id,
        title=c.title or (c.description[:80] if c.description else ""),
        description=c.description,
        type=c.type,
        direction=c.direction,
        explicitOrImplicit=c.explicitOrImplicit,
        flags=list(c.flags) if c.flags else [],
        confidence=c.confidence,
        sourceType=_ui_source_type(c.sourceType),
        sourceId=c.sourceId,
        sourceRef=c.sourceRef,
        sourceThreadId=c.sourceThreadId,
        sourceSender=c.sourceSender,
        sourceText=getattr(c, "sourceText", None),
        detectionReasoning=getattr(c, "detectionReasoning", None),
        estimatedMinutes=estimated,
        suggestedDueDate=_extract_due_date(c.deadlines),
        reminderDate=getattr(c, "reminderDate", None),
        notes=getattr(c, "notes", None),
        link=getattr(c, "link", None),
        suggestedPriority=suggested_priority,
        priorityLevel=priority_level,
        suggestedStatus=suggested_status,
        priorityExplanation="",
        isQuickTask=(estimated <= 3),
        status=c.status,
        acceptedAt=c.acceptedAt,
        dismissedAt=c.dismissedAt,
        createdAt=c.createdAt,
        dealId=c.dealId,
        primaryContextId=c.primaryContextId,
        contextName=getattr(context, "name", None) if context is not None else None,
        # Rollout-06 contract: flag off → the new fields stay None. The id is the loaded
        # (user-scoped) initiative's, never the raw column.
        initiativeId=(x.initiative.id if (settings.ENABLE_UI_V14 and x.initiative is not None) else None),
        initiativeName=(initiative_label(c, initiative=x.initiative, ownership=ownership, context=context)
                        if settings.ENABLE_UI_V14 else None),
        projectLabel=ownership.get("project_label"),
        projectOwner=ownership.get("project_owner"),
        userIsOwner=user_is_owner if isinstance(user_is_owner, bool) else None,
        ownershipReasoning=ownership.get("reasoning"),
        # v2.2 Composition Layer. Use getattr so old test fixtures backed by
        # SimpleNamespace mocks (no v2.2 columns) keep working.
        outputClass=(getattr(c, "outputClass", None).value
                     if getattr(c, "outputClass", None) is not None else None),
        compositionOrigin=(getattr(c, "compositionOrigin", None).value
                           if getattr(c, "compositionOrigin", None) is not None else None),
        atomicRecord=getattr(c, "atomicRecord", None),
        counterpartyName=getattr(c, "counterpartyName", None),
        counterpartyEmailOrDomain=getattr(c, "counterpartyEmailOrDomain", None),
        # Deal context (joined by dealId at the call site)
        dealName=deal_context.dealName if deal_context is not None else None,
        dealValue=deal_context.dealValue if deal_context is not None else None,
        dealStage=deal_context.dealStage if deal_context is not None else None,
        # Completion detection
        completedAt=getattr(c, "completedAt", None),
        closureChannel=getattr(c, "closureChannel", None),
        closureConfidence=getattr(c, "closureConfidence", None),
        closureArtifactId=getattr(c, "closureArtifactId", None),
        closureThreadId=x.closure_thread_id,
        # Linked Task id (deep-link target)
        taskId=task_id,
        # Linked Task's manual agenda rank (overlay shows this as the card #)
        agendaOrder=agenda_order,
    )

    if not settings.ENABLE_UI_V14:
        return resp

    # ── Rollout 06 enrichment ───────────────────────────────────────────────
    # Once a Task exists it is the source of truth for the editable fields (the
    # dashboard edits the Task, the sidebar PATCHes the commitment and the backend
    # mirrors it onto the Task — see update_commitment).
    if task is not None:
        resp.title = task.title or resp.title
        resp.description = task.description or resp.description
        resp.suggestedDueDate = task.dueDate
        resp.reminderDate = task.reminderDate
        resp.estimatedMinutes = task.estimatedMinutes or resp.estimatedMinutes
        resp.notes = task.notes
        resp.link = task.link
        resp.area = task.category
    else:
        resp.area = getattr(c, "area", None)
    holder, owner = _people(c, ownership, x.me_email)
    resp.holder = holder
    resp.holders = [] if holder.isMe else [holder, *(PersonRef(name=h.get("name"), email=h.get("email"), isMe=False) for h in (c.extraHolders or []))]
    resp.owner = owner
    resp.owedTo = _owed_to(c, x.me_email)
    resp.projectDueDate = getattr(context, "dueDate", None) if context is not None else None
    resp.nextFollowUpAt = getattr(c, "nextFollowUpAt", None)
    resp.closureReason = getattr(c, "closureReason", None)
    resp.subtasks = [
        SubtaskRef(id=t.id, title=t.title, completed=(t.status == TaskStatus.completed))
        for t in x.subtasks
    ]
    resp.subtaskCount = len(resp.subtasks)
    resp.sourceThreadMessageCount = x.thread_message_count
    return resp


def agenda_rank_by_commitment(db: Session, user_id: UUID) -> dict:
    """Map commitmentId → 1-based contiguous agenda rank of its linked root task,
    ranked over the user's active (non-completed) root tasks by agendaOrder. Mirrors
    the dashboard's per-scope numbering so the overlay card shows the same #."""
    rows = db.query(Task.commitmentId, Task.agendaOrder).filter(
        Task.userId == user_id,
        Task.parentId.is_(None),
        Task.status != TaskStatus.completed,
        Task.status != TaskStatus.pending,
        Task.agendaOrder.isnot(None),
    ).order_by(Task.agendaOrder.asc()).all()
    out: dict = {}
    for i, (cid, _order) in enumerate(rows):
        if cid is not None:
            out[cid] = i + 1
    return out


def contexts_by_id(db: Session, user_id: UUID, commitments) -> dict:
    """Batch-load the primaryContext rows so every card can show its ⓘ project/owner
    block (cached Gate C tag) without an N+1. User-scoped: a foreign context id on a
    row never leaks another tenant's name / due date."""
    ctx_ids = {c.primaryContextId for c in commitments if c.primaryContextId}
    if not ctx_ids:
        return {}
    return {ctx.id: ctx for ctx in db.query(Context).filter(
        Context.id.in_(ctx_ids), Context.userId == user_id,
    ).all()}


def to_display_list(
    db: Session,
    user: User,
    commitments: List[Commitment],
) -> List[CommitmentDisplayResponse]:
    """Batch-join everything a card needs, then map to display responses.

    One query per join (never per row): deal context by dealId, linked Task by
    commitmentId, agenda ranks, project contexts, and — under ENABLE_UI_V14 — the
    Tasks' children (subtasks) and the processed-message count per source thread.
    The closing email's thread (closureThreadId) is resolved for every caller so the
    sidebar's "view the email that completed this" arrow works from any list.
    """
    if not commitments:
        return []
    user_id = user.id

    deal_ids = {c.dealId for c in commitments if c.dealId}
    deal_by_id: dict = {}
    if deal_ids:
        for d in db.query(DealContext).filter(
            DealContext.userId == user_id,
            DealContext.dealId.in_(deal_ids),
        ).all():
            deal_by_id[d.dealId] = d

    commit_ids = [c.id for c in commitments]
    task_by_commit: dict = {}
    for t in db.query(Task).filter(
        Task.userId == user_id,
        Task.commitmentId.in_(commit_ids),
    ).all():
        task_by_commit[t.commitmentId] = t
    rank_by_commit = agenda_rank_by_commitment(db, user_id)
    ctx_by_id = contexts_by_id(db, user_id, commitments)
    init_ids = {c.initiativeId for c in commitments if getattr(c, "initiativeId", None)}
    init_by_id: dict = {}
    if init_ids:
        init_by_id = {i.id: i for i in db.query(Initiative).filter(
            Initiative.id.in_(init_ids), Initiative.userId == user_id,
        ).all()}

    children_by_task: dict = {}
    count_by_thread: dict = {}
    if settings.ENABLE_UI_V14:
        task_ids = [t.id for t in task_by_commit.values()]
        if task_ids:
            for child in db.query(Task).filter(
                Task.userId == user_id,
                Task.parentId.in_(task_ids),
            ).order_by(Task.childPosition.asc(), Task.createdAt.asc()).all():
                children_by_task.setdefault(child.parentId, []).append(child)
        thread_ids = {c.sourceThreadId for c in commitments if c.sourceThreadId}
        if thread_ids:
            for tid, n in db.query(EmailProcessed.threadId, func.count(EmailProcessed.id)).filter(
                EmailProcessed.userId == user_id,
                EmailProcessed.threadId.in_(thread_ids),
            ).group_by(EmailProcessed.threadId).all():
                count_by_thread[tid] = int(n)

    # Resolve the thread of each completing email (closureArtifactId → threadId) so
    # the sidebar can navigate to it even when the completion happened elsewhere.
    artifact_ids = {c.closureArtifactId for c in commitments if getattr(c, "closureArtifactId", None)}
    thread_by_email: dict = {}
    if artifact_ids:
        thread_by_email = {
            eid: tid
            for eid, tid in db.query(EmailProcessed.emailId, EmailProcessed.threadId).filter(
                EmailProcessed.userId == user_id,
                EmailProcessed.emailId.in_(artifact_ids),
            ).all()
        }

    out: List[CommitmentDisplayResponse] = []
    for c in commitments:
        task = task_by_commit.get(c.id)
        out.append(to_display_response(
            c,
            extras=DisplayExtras(
                deal_context=deal_by_id.get(c.dealId) if c.dealId else None,
                task=task,
                agenda_order=rank_by_commit.get(c.id),
                context=ctx_by_id.get(c.primaryContextId) if c.primaryContextId else None,
                subtasks=children_by_task.get(task.id, []) if task is not None else [],
                thread_message_count=count_by_thread.get(c.sourceThreadId) if c.sourceThreadId else None,
                closure_thread_id=thread_by_email.get(getattr(c, "closureArtifactId", None)),
                me_email=user.email,
                initiative=init_by_id.get(getattr(c, "initiativeId", None)),
            ),
        ))
    return out
