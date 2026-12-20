"""Feedback endpoints for capturing false-negative reports and listing candidates."""
import os
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional
from uuid import UUID, uuid4

import structlog
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.auth import build_user_identity, get_current_user
from app.config import settings
from app.database import get_db
from app.feedback_helpers import (
    AREAS,
    CLOSED_STATUSES,
    DEV_STATUSES,
    PRIORITIES,
    SLA_ACTIVE_STATUSES,
    TICKET_TYPES,
    VERIFY_STEPS,
    default_review_on,
    derive_title,
    due_for_review_criteria,
    feedback_new_over_criteria,
    feedback_sla,
    feedback_sla_criteria,
    feedback_types_for,
    record_edit_diff,
    ticket_type,
)
from app.models import (
    Commitment,
    EmailProcessed,
    FailureStage,
    FeedbackAttachment,
    FeedbackComment,
    FeedbackEvent,
    FeedbackType,
    MeetingProcessed,
    ModelInvocation,
    SuggestionFeedback,
    User,
    UserOrgChart,
)
from app.models.feedback import find_group_ticket, ticket_criteria
from app.routes.commitments._shared import require_ui_v14  # noqa: E402
from app.schemas import (
    CreateCommentRequest,
    CreateManualFeedbackRequest,
    FalseNegativeCandidateResponse,
    FalseNegativeRequest,
    FeedbackAccessResponse,
    FeedbackAttachmentOut,
    FeedbackCase,
    FeedbackCommentOut,
    FeedbackDashboardEmail,
    FeedbackDashboardMeeting,
    FeedbackDashboardPage,
    FeedbackDashboardRow,
    FeedbackDashboardStats,
    FeedbackDashboardUser,
    FeedbackEventOut,
    FeedbackTeamMember,
    FieldChangeRequest,
    FlagEditRequest,
    MoveCaseRequest,
    OrgchartReplayResult,
    ReplayInvocation,
    ReplayListResponse,
    ReplayModelsResponse,
    ReplayRequest,
    ReplayResult,
    SetDevStatusRequest,
    SuccessResponse,
    SuggestionFeedbackResponse,
    UpdateFeedbackRequest,
    UserCountBucket,
)
from app.services import feedback_uploads
from app.services.ai.gemini import ALLOWED_REPLAY_MODELS, _generate
from app.services.ai.invocation_capture import write_invocation_row
from app.services.detection.commitment_detector import (
    COMMITMENT_DETECTION_PROMPT_VERSION,
    _format_user_identity_block,
    parse_detection_response,
    rewrite_identity_block,
)
from app.services.feedback_access import (
    log_access,
    mask_email,
    owner_visible,
    redact_row,
    visible_owner_clause,
)

logger = structlog.get_logger()
router = APIRouter()


def is_feedback_team(user: User) -> bool:
    """True when the user's id is on the team allowlist (settings.FEEDBACK_TEAM_USER_IDS).
    Empty allowlist = nobody: fail closed."""
    return bool(user.id) and str(user.id).lower() in settings.feedback_team_user_ids


async def require_feedback_team(current_user: User = Depends(get_current_user)) -> User:
    """Gate for the team dashboard: it shows every user's feedback (email subjects,
    prompts, edits), so only the internal team may read it or change tickets."""
    if not is_feedback_team(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Feedback dashboard is team-only")
    return current_user


def _log_event(db: Session, feedback_id: UUID, actor: Optional[str], kind: str,
               from_value: Any = None, to_value: Any = None) -> None:
    """Append one activity-log row (shown in the ticket panel)."""
    def _s(v: Any) -> Optional[str]:
        if v is None:
            return None
        return v.isoformat() if hasattr(v, "isoformat") else str(v)
    db.add(FeedbackEvent(feedbackId=feedback_id, actor=actor, kind=kind,
                         fromValue=_s(from_value), toValue=_s(to_value)))


def _require_visible_owner(db: Session, owner_id: UUID) -> None:
    """SEC-11: 404 (not 403, so existence is not leaked) for customers who have not opted in."""
    if not owner_visible(db, owner_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")


def _visible_feedback(db: Session, feedback_id: UUID) -> SuggestionFeedback:
    """The feedback row, or 404 when missing or owned by a non-opted-in customer."""
    fb = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == feedback_id).first()
    if fb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    _require_visible_owner(db, fb.userId)
    return fb


@router.get("/access", response_model=FeedbackAccessResponse)
async def feedback_access(current_user: User = Depends(get_current_user)):
    """Whether the caller may open the team dashboard. Lets the web app hide the nav
    link without probing a gated endpoint."""
    return FeedbackAccessResponse(isTeam=is_feedback_team(current_user))


@router.get("/team", response_model=List[FeedbackTeamMember])
async def feedback_team(
    _team: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Registered users on the team allowlist: the assignee picker."""
    users = db.query(User).order_by(User.name, User.email).all()
    return [
        FeedbackTeamMember(id=u.id, email=u.email, name=u.name)
        for u in users if is_feedback_team(u)
    ]


@router.post("/field-change", response_model=SuggestionFeedbackResponse, dependencies=[Depends(require_ui_v14)])
async def report_field_change(
    payload: FieldChangeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Rollout 06: one generic edit-feedback write for a change the card made
    client-side — today the agenda placement ({field: 'placement', before, after}).
    Holder / owner / project changes are recorded server-side by their endpoints.
    Coalesces with other edits on the same commitment inside the 60-minute window.
    """
    commitment = db.query(Commitment).filter(
        Commitment.id == payload.commitmentId,
        Commitment.userId == current_user.id,
    ).first()
    if not commitment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")
    email_processed_id: Optional[UUID] = None
    if payload.emailId:
        ep = db.query(EmailProcessed).filter(
            EmailProcessed.emailId == payload.emailId,
            EmailProcessed.userId == current_user.id,
        ).first()
        email_processed_id = ep.id if ep else None
    row = record_edit_diff(
        db, current_user, commitment,
        {payload.field: {"before": payload.before, "after": payload.after}},
        email_processed_id=email_processed_id,
    )
    db.commit()
    db.refresh(row)
    return SuggestionFeedbackResponse.model_validate(row)


@router.post("/flag-edit", response_model=SuggestionFeedbackResponse)
async def flag_edit(
    payload: FlagEditRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The user says Togi should have known the edit they just made. Flags the latest
    edit row for their commitment, which makes it a ticket (grouped by edited fields)."""
    row = (
        db.query(SuggestionFeedback)
        .join(Commitment, Commitment.id == SuggestionFeedback.commitmentId)
        .filter(
            SuggestionFeedback.commitmentId == payload.commitmentId,
            SuggestionFeedback.feedbackType == FeedbackType.edit,
            Commitment.userId == current_user.id,
        )
        .order_by(desc(SuggestionFeedback.createdAt))
        .first()
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No edit to flag on this commitment")
    if not row.userFlagged:
        row.userFlagged = True
        _log_event(db, row.id, current_user.email, "flagged", None, "Togi should have known this")
        if row.groupId is None and row.devStatus == "new":
            row.groupId = find_group_ticket(db, row)
    db.commit()
    db.refresh(row)
    logger.info("feedback_edit_flagged", feedback_id=str(row.id), commitment_id=str(payload.commitmentId))
    return SuggestionFeedbackResponse.model_validate(row)


@router.post("/false-negative", response_model=SuggestionFeedbackResponse)
async def report_false_negative(
    payload: FalseNegativeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Report an email or meeting where Togi missed a commitment.

    Exactly one of gmailMessageId / emailProcessedId / meetingProcessedId must be supplied.
    """
    refs = [payload.gmailMessageId, payload.emailProcessedId, payload.meetingProcessedId]
    if sum(1 for r in refs if r) != 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Exactly one of gmailMessageId, emailProcessedId, meetingProcessedId must be set",
        )

    email_processed_id: Optional[UUID] = None
    meeting_processed_id: Optional[UUID] = None

    if payload.gmailMessageId:
        email = db.query(EmailProcessed).filter(
            EmailProcessed.emailId == payload.gmailMessageId,
            EmailProcessed.userId == current_user.id,
        ).first()
        if not email:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Email has not been processed by Togi yet",
            )
        email_processed_id = email.id
    elif payload.emailProcessedId:
        email = db.query(EmailProcessed).filter(
            EmailProcessed.id == payload.emailProcessedId,
            EmailProcessed.userId == current_user.id,
        ).first()
        if not email:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Email not found",
            )
        email_processed_id = email.id
    else:
        meeting = db.query(MeetingProcessed).filter(
            MeetingProcessed.id == payload.meetingProcessedId,
            MeetingProcessed.userId == current_user.id,
        ).first()
        if not meeting:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Meeting not found",
            )
        meeting_processed_id = meeting.id

    feedback = SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.false_negative,
        emailProcessedId=email_processed_id,
        meetingProcessedId=meeting_processed_id,
        reasonCategory=payload.reasonCategory,
        reasonText=payload.reasonText,
        pipeline=payload.pipeline,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)

    logger.info(
        "False-negative reported",
        user_id=str(current_user.id),
        email_id=str(email_processed_id) if email_processed_id else None,
        meeting_id=str(meeting_processed_id) if meeting_processed_id else None,
        reason_category=payload.reasonCategory,
    )

    return feedback


@router.get("/candidates/emails", response_model=List[FalseNegativeCandidateResponse])
async def list_false_negative_candidates(
    days: int = Query(7, ge=1, le=30),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Recent processed emails for this user where Togi extracted zero action items —
    candidates the user might want to flag as missed commitments."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = (
        db.query(EmailProcessed)
        .filter(
            EmailProcessed.userId == current_user.id,
            EmailProcessed.actionItemsExtracted == 0,
            EmailProcessed.processedAt >= since,
        )
        .order_by(desc(EmailProcessed.processedAt))
        .limit(limit)
        .all()
    )

    out: List[FalseNegativeCandidateResponse] = []
    for r in rows:
        out.append(
            FalseNegativeCandidateResponse.model_validate({
                "id": r.id,
                "emailId": r.emailId,
                "threadId": r.threadId,
                "subject": r.subject,
                "from": r.from_,
                "processedAt": r.processedAt,
                "isRead": r.isRead,
            })
        )
    return out


# ============================================================================
# Team-wide feedback dashboard (team allowlist only — require_feedback_team)
#
# These endpoints are intentionally NOT scoped to the caller — they return
# feedback across all users so the team can triage detection quality together.
# Remove this whole section (plus the frontend page) when the feature is no
# longer needed.
# ============================================================================


def _build_row(fb: SuggestionFeedback, user: User, email: Optional[EmailProcessed],
               meeting: Optional[MeetingProcessed], assignee: Optional[User] = None,
               case_count: int = 1, comment_count: int = 0, attachment_count: int = 0,
               blocker_closed: bool = False) -> FeedbackDashboardRow:
    email_schema: Optional[FeedbackDashboardEmail] = None
    if email is not None:
        email_schema = FeedbackDashboardEmail.model_validate({
            "id": email.id,
            "emailId": email.emailId,
            "threadId": email.threadId,
            "subject": email.subject,
            "from": email.from_,
        })
    meeting_schema: Optional[FeedbackDashboardMeeting] = None
    if meeting is not None:
        meeting_schema = FeedbackDashboardMeeting(
            id=meeting.id,
            meetingId=meeting.meetingId,
            meetingName=meeting.meetingName,
        )
    sla_due_at, sla_state = feedback_sla(fb)
    return FeedbackDashboardRow(
        id=fb.id,
        ticketNumber=fb.ticketNumber or 0,
        userId=fb.userId,
        userEmail=user.email,
        userName=user.name,
        feedbackType=fb.feedbackType,
        pipeline=fb.pipeline,
        reasonCategory=fb.reasonCategory,
        reasonText=fb.reasonText,
        editDiff=fb.editDiff,
        originalSuggestion=fb.originalSuggestion,
        commitmentType=fb.commitmentType,
        flags=fb.flags,
        failureStage=fb.failureStage,
        devStatus=fb.devStatus or "new",
        devStatusAt=fb.devStatusAt,
        devStatusBy=fb.devStatusBy,
        devTargetDate=fb.devTargetDate,
        devStartDate=fb.devStartDate,
        completedAt=fb.completedAt,
        resolutionNote=fb.resolutionNote,
        verifyStep=fb.verifyStep,
        reviewOn=fb.reviewOn,
        reviewTrigger=fb.reviewTrigger,
        reviewAfterId=fb.reviewAfterId,
        dueForReview=(fb.devStatus == "long_term" and (
            blocker_closed or (fb.reviewOn is not None and fb.reviewOn <= datetime.now(timezone.utc).date()))),
        title=derive_title(fb, email.subject if email is not None else (meeting.meetingName if meeting is not None else None)),
        body=fb.body,
        ticketType=ticket_type(fb.feedbackType),
        intakeChannel=fb.intakeChannel,
        priority=fb.priority or "med",
        area=fb.area,
        assigneeId=fb.assigneeId,
        assigneeName=(assignee.name or assignee.email) if assignee is not None else None,
        userFlagged=fb.userFlagged,
        groupId=fb.groupId,
        caseCount=case_count,
        commentCount=comment_count,
        attachmentCount=attachment_count,
        slaDueAt=sla_due_at,
        slaState=sla_state,
        createdAt=fb.createdAt,
        suggestionId=fb.suggestionId,
        emailProcessedId=fb.emailProcessedId,
        email=email_schema,
        meetingProcessedId=fb.meetingProcessedId,
        meeting=meeting_schema,
    )


@router.get("/dashboard", response_model=FeedbackDashboardPage)
async def list_feedback_dashboard(
    userId: Optional[UUID] = Query(None),
    feedbackType: Optional[FeedbackType] = Query(None),
    failureStage: Optional[FailureStage] = Query(None),
    reasonCategory: Optional[str] = Query(None),
    devStatus: Optional[str] = Query(None),  # any of feedback_helpers.DEV_STATUSES
    ticketType: Optional[str] = Query(None),  # dismissed | missed | edited | ui | backend
    priority: Optional[str] = Query(None),  # low | med | high
    assigneeId: Optional[str] = Query(None),  # user id, or "none" for unassigned
    review: Optional[str] = Query(None),  # "due" = Long Term tickets due for review
    includeCases: bool = Query(False),  # true = also list grouped cases (raw capture view)
    q: Optional[str] = Query(None, max_length=200),  # search: FB-<n>, title, body, user's note
    sla: Optional[str] = Query(None),  # due_soon | overdue — rows past the SLA warn / deadline (feedback_sla)
    # Feature the row came from (one pipeline each) and where the fix lives; unknown values 422.
    flow: Optional[Literal["commitments", "completions", "waiting_on", "closure", "manual"]] = Query(None),
    area: Optional[Literal["ui", "backend", "detection", "none"]] = Query(None),  # none = untagged
    since: Optional[datetime] = Query(None),
    until: Optional[datetime] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Team-wide feedback list with filters. NOT scoped to the caller, but customers who
    have not opted in are excluded, and emails/bodies are redacted (open a row for them)."""
    query = db.query(SuggestionFeedback).filter(visible_owner_clause())
    if not includeCases:
        query = query.filter(ticket_criteria())

    if userId is not None:
        query = query.filter(SuggestionFeedback.userId == userId)
    if feedbackType is not None:
        query = query.filter(SuggestionFeedback.feedbackType == feedbackType)
    if failureStage is not None:
        query = query.filter(SuggestionFeedback.failureStage == failureStage)
    if reasonCategory is not None:
        query = query.filter(SuggestionFeedback.reasonCategory == reasonCategory)
    if devStatus is not None:
        query = query.filter(SuggestionFeedback.devStatus == devStatus)
    if ticketType in TICKET_TYPES:
        query = query.filter(SuggestionFeedback.feedbackType.in_(feedback_types_for(ticketType)))
    if priority is not None:
        query = query.filter(SuggestionFeedback.priority == priority)
    if assigneeId == "none":
        query = query.filter(SuggestionFeedback.assigneeId.is_(None))
    elif assigneeId:
        try:
            query = query.filter(SuggestionFeedback.assigneeId == UUID(assigneeId))
        except ValueError:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="assigneeId must be a UUID or 'none'")
    if sla in ("due_soon", "overdue"):
        query = query.filter(feedback_sla_criteria(sla))
    if review == "due":
        query = query.filter(due_for_review_criteria())
    if flow is not None:
        # One feature per pipeline; the write path sets pipeline, so no client tagging.
        _flow_pipelines = {
            "commitments": ["commitment_v1"],
            "completions": ["completion_v1"],
            "waiting_on": ["counterparty_v1"],
            "closure": ["closure_v1"],
            "manual": ["manual"],
        }.get(flow)
        if _flow_pipelines:
            query = query.filter(SuggestionFeedback.pipeline.in_(_flow_pipelines))
    if area == "none":
        query = query.filter(SuggestionFeedback.area.is_(None))
    elif area:
        query = query.filter(SuggestionFeedback.area == area)
    if q:
        term = q.strip()
        m = re.fullmatch(r"(?i)(?:fb-?)?(\d+)", term)
        like = f"%{term}%"
        conds = [SuggestionFeedback.title.ilike(like), SuggestionFeedback.body.ilike(like),
                 SuggestionFeedback.reasonText.ilike(like), SuggestionFeedback.reasonCategory.ilike(like)]
        if m:
            conds.append(SuggestionFeedback.ticketNumber == int(m.group(1)))
        query = query.filter(or_(*conds))
    if since is not None:
        query = query.filter(SuggestionFeedback.createdAt >= since)
    if until is not None:
        query = query.filter(SuggestionFeedback.createdAt <= until)

    total = query.count()
    feedback_rows = (
        query.order_by(desc(SuggestionFeedback.createdAt))
        .offset(offset)
        .limit(limit)
        .all()
    )

    # Bulk-fetch related users / emails / meetings so we don't N+1
    user_ids = {fb.userId for fb in feedback_rows} | {fb.assigneeId for fb in feedback_rows if fb.assigneeId}
    email_ids = {fb.emailProcessedId for fb in feedback_rows if fb.emailProcessedId}
    meeting_ids = {fb.meetingProcessedId for fb in feedback_rows if fb.meetingProcessedId}

    users_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()
    } if user_ids else {}
    emails_by_id = {
        e.id: e for e in db.query(EmailProcessed).filter(EmailProcessed.id.in_(email_ids)).all()
    } if email_ids else {}
    meetings_by_id = {
        m.id: m for m in db.query(MeetingProcessed).filter(MeetingProcessed.id.in_(meeting_ids)).all()
    } if meeting_ids else {}

    ticket_ids = [fb.id for fb in feedback_rows if fb.groupId is None]
    case_counts = dict(
        db.query(SuggestionFeedback.groupId, func.count(SuggestionFeedback.id))
        .filter(SuggestionFeedback.groupId.in_(ticket_ids))
        .group_by(SuggestionFeedback.groupId)
        .all()
    ) if ticket_ids else {}
    row_ids = [fb.id for fb in feedback_rows]

    def _counts_by_feedback(model) -> Dict[UUID, int]:
        if not row_ids:
            return {}
        return dict(db.query(model.feedbackId, func.count(model.id))
                    .filter(model.feedbackId.in_(row_ids)).group_by(model.feedbackId).all())
    comment_counts = _counts_by_feedback(FeedbackComment)
    attachment_counts = _counts_by_feedback(FeedbackAttachment)
    blocker_ids = {fb.reviewAfterId for fb in feedback_rows if fb.reviewAfterId}
    closed_blockers = {
        bid for (bid,) in db.query(SuggestionFeedback.id).filter(
            SuggestionFeedback.id.in_(blocker_ids), SuggestionFeedback.devStatus.in_(CLOSED_STATUSES)).all()
    } if blocker_ids else set()

    out: List[FeedbackDashboardRow] = []
    for fb in feedback_rows:
        u = users_by_id.get(fb.userId)
        if u is None:
            continue  # User cascaded away; skip.
        e = emails_by_id.get(fb.emailProcessedId) if fb.emailProcessedId else None
        m = meetings_by_id.get(fb.meetingProcessedId) if fb.meetingProcessedId else None
        out.append(redact_row(_build_row(
            fb, u, e, m, users_by_id.get(fb.assigneeId) if fb.assigneeId else None,
            1 + case_counts.get(fb.id, 0),
            comment_counts.get(fb.id, 0), attachment_counts.get(fb.id, 0),
            blocker_closed=fb.reviewAfterId in closed_blockers)))

    return FeedbackDashboardPage(rows=out, total=total, limit=limit, offset=offset)


@router.get("/dashboard/stats", response_model=FeedbackDashboardStats)
async def feedback_dashboard_stats(
    since: Optional[datetime] = Query(None),
    until: Optional[datetime] = Query(None),
    _current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Aggregate counts across all users' feedback, optionally windowed."""
    base = db.query(SuggestionFeedback).filter(visible_owner_clause())
    if since is not None:
        base = base.filter(SuggestionFeedback.createdAt >= since)
    if until is not None:
        base = base.filter(SuggestionFeedback.createdAt <= until)

    total = base.count()

    def _counts(column) -> Dict[str, int]:
        rows = (
            base.with_entities(column, func.count(SuggestionFeedback.id))
            .group_by(column)
            .all()
        )
        out: Dict[str, int] = {}
        for key, count in rows:
            if key is None:
                k = "_null"
            elif hasattr(key, "value"):
                k = key.value
            else:
                k = str(key)
            out[k] = count
        return out

    by_type = _counts(SuggestionFeedback.feedbackType)
    by_stage = _counts(SuggestionFeedback.failureStage)
    by_reason = _counts(SuggestionFeedback.reasonCategory)
    by_dev_status = _counts(SuggestionFeedback.devStatus)

    user_rows = (
        base.with_entities(
            SuggestionFeedback.userId, func.count(SuggestionFeedback.id)
        )
        .group_by(SuggestionFeedback.userId)
        .all()
    )
    user_ids = [uid for uid, _ in user_rows]
    users_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()
    } if user_ids else {}
    by_user: List[UserCountBucket] = []
    for uid, count in user_rows:
        u = users_by_id.get(uid)
        if u is None:
            continue
        by_user.append(UserCountBucket(
            userId=uid,
            userEmail=mask_email(u.email),
            userName=u.name,
            count=count,
        ))
    by_user.sort(key=lambda b: b.count, reverse=True)

    # SLA counters are deliberately NOT windowed by since/until — an overdue
    # ticket from last month is still overdue. Drives the dashboard banner + nav badge.
    count_q = db.query(func.count(SuggestionFeedback.id)).filter(visible_owner_clause())
    sla_overdue = count_q.filter(feedback_sla_criteria("overdue")).scalar() or 0
    sla_due_soon = count_q.filter(feedback_sla_criteria("due_soon")).scalar() or 0
    new_over_limit = count_q.filter(feedback_new_over_criteria()).scalar() or 0
    open_q = count_q.filter(ticket_criteria(), SuggestionFeedback.devStatus.in_(SLA_ACTIVE_STATUSES))
    open_tickets = open_q.scalar() or 0
    unassigned_open = open_q.filter(SuggestionFeedback.assigneeId.is_(None)).scalar() or 0
    due_for_review = count_q.filter(due_for_review_criteria()).scalar() or 0

    return FeedbackDashboardStats(
        total=total,
        byType=by_type,
        byFailureStage=by_stage,
        byReasonCategory=by_reason,
        byDevStatus=by_dev_status,
        slaDueSoon=sla_due_soon,
        slaOverdue=sla_overdue,
        newOverLimit=new_over_limit,
        openTickets=open_tickets,
        unassignedOpen=unassigned_open,
        dueForReview=due_for_review,
        byUser=by_user,
        range={"since": since, "until": until},
    )


@router.get("/dashboard/users", response_model=List[FeedbackDashboardUser])
async def feedback_dashboard_users(
    _current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """All users who have at least one feedback row — used to populate the filter dropdown."""
    rows = (
        db.query(
            User.id, User.email, User.name, func.count(SuggestionFeedback.id),
        )
        .join(SuggestionFeedback, SuggestionFeedback.userId == User.id)
        .filter(visible_owner_clause())
        .group_by(User.id, User.email, User.name)
        .order_by(desc(func.count(SuggestionFeedback.id)))
        .all()
    )
    return [
        FeedbackDashboardUser(id=uid, email=mask_email(email), name=name, feedbackCount=count)
        for uid, email, name, count in rows
    ]


@router.get("/dashboard/{feedback_id}", response_model=FeedbackDashboardRow)
async def open_feedback_dashboard_row(
    feedback_id: UUID,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Explicit open of one row: full emails and bodies. Writes an access_log row."""
    fb = _visible_feedback(db, feedback_id)
    owner = db.query(User).filter(User.id == fb.userId).first()
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    email = db.query(EmailProcessed).filter(EmailProcessed.id == fb.emailProcessedId).first() if fb.emailProcessedId else None
    meeting = db.query(MeetingProcessed).filter(MeetingProcessed.id == fb.meetingProcessedId).first() if fb.meetingProcessedId else None
    assignee = db.query(User).filter(User.id == fb.assigneeId).first() if fb.assigneeId else None
    log_access(db, actor=current_user, subject_user_id=fb.userId,
               endpoint="GET /api/feedback/dashboard/{id}", resource_type="feedback", resource_id=fb.id)
    db.commit()
    return _build_row(fb, owner, email, meeting, assignee)


@router.patch("/{feedback_id}/status", response_model=SuccessResponse)
async def set_feedback_dev_status(
    feedback_id: UUID,
    payload: SetDevStatusRequest,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Move a ticket between the seven statuses (feedback_helpers.DEV_STATUSES).
    - new: clears devStatusAt/By, target and start date, completion, note, verify step, review fields.
    - in_progress: stamps devStartDate the first time.
    - verifying: verifyStep defaults to internal.
    - long_term: reviewOn (default FEEDBACK_LONG_TERM_REVIEW_DAYS out), optional
      reviewTrigger / reviewAfterId (a ticket whose close resurfaces this one).
    - done / archived: resolutionNote required (body, or one already stored); stamps completedAt.
    devTargetDate is written only when the body carries it. Team-only."""
    if payload.devStatus not in DEV_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"devStatus must be one of {DEV_STATUSES}",
        )
    if payload.verifyStep is not None and payload.verifyStep not in VERIFY_STEPS:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail=f"verifyStep must be one of {VERIFY_STEPS}")
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    fb = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == feedback_id).first()
    if fb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")

    if payload.reviewAfterId is not None:
        if payload.reviewAfterId == feedback_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A ticket can't wait on itself")
        if db.query(SuggestionFeedback.id).filter(SuggestionFeedback.id == payload.reviewAfterId).first() is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="reviewAfterId: ticket not found")

    note = (payload.resolutionNote or "").strip()
    new_status = payload.devStatus
    if new_status in CLOSED_STATUSES and not (note or (fb.devStatus == new_status and fb.resolutionNote)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="resolutionNote is required to move a ticket to done or archived",
        )

    now = datetime.now(timezone.utc)
    changed = fb.devStatus != new_status
    if (payload.overdueReason or "").strip():
        _log_event(db, fb.id, current_user.email, "overdue_reason", None, payload.overdueReason.strip())
    if changed:
        _log_event(db, fb.id, current_user.email, "status", fb.devStatus, new_status)
    if note and new_status in CLOSED_STATUSES:
        _log_event(db, fb.id, current_user.email, "resolutionNote", None, note)
    fb.devStatus = new_status
    if new_status == "new":
        fb.devStatusAt = None
        fb.devStatusBy = None
        fb.devTargetDate = None
        fb.devStartDate = None
        fb.completedAt = None
        fb.resolutionNote = None
        fb.verifyStep = None
        fb.reviewOn = None
        fb.reviewTrigger = None
        fb.reviewAfterId = None
    else:
        if changed or fb.devStatusAt is None:
            # stamped on entry only: the Discuss limit counts from when it got there
            fb.devStatusAt = now
            fb.devStatusBy = current_user.email
        if "devTargetDate" in payload.model_fields_set:
            fb.devTargetDate = payload.devTargetDate
        if new_status == "in_progress" and fb.devStartDate is None:
            fb.devStartDate = now.date()
        if new_status == "verifying":
            fb.verifyStep = payload.verifyStep or fb.verifyStep or "internal"
        if new_status == "long_term":
            fields = payload.model_fields_set
            if "reviewOn" in fields and payload.reviewOn is not None:
                fb.reviewOn = payload.reviewOn
            elif changed or fb.reviewOn is None:
                fb.reviewOn = default_review_on(now.date())
            if "reviewTrigger" in fields:
                fb.reviewTrigger = (payload.reviewTrigger or "").strip() or None
            if "reviewAfterId" in fields:
                fb.reviewAfterId = payload.reviewAfterId
            _log_event(db, fb.id, current_user.email, "reviewOn", None, fb.reviewOn)
        if new_status in CLOSED_STATUSES:
            if changed or fb.completedAt is None:  # re-saving the note keeps the close date
                fb.completedAt = now
            if note:
                fb.resolutionNote = note
        else:
            fb.completedAt = None
    db.commit()
    logger.info(
        "feedback_dev_status_set",
        feedback_id=str(feedback_id),
        dev_status=new_status,
        by=str(current_user.id),
    )
    return SuccessResponse()


@router.patch("/{feedback_id}", response_model=SuccessResponse)
async def update_feedback_ticket(
    feedback_id: UUID,
    payload: UpdateFeedbackRequest,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Edit ticket fields in place: title, body, priority, area, assignee, target date,
    verification step, and UI/Backend on manual tickets. Team-only."""
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    fb = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == feedback_id).first()
    if fb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    fields = payload.model_fields_set
    bad = lambda msg: HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=msg)  # noqa: E731
    if "priority" in fields and payload.priority not in PRIORITIES:
        raise bad(f"priority must be one of {PRIORITIES}")
    if "verifyStep" in fields and payload.verifyStep is not None and payload.verifyStep not in VERIFY_STEPS:
        raise bad(f"verifyStep must be one of {VERIFY_STEPS}")
    if "area" in fields and payload.area is not None and payload.area not in AREAS:
        raise bad(f"area must be one of {AREAS}")
    if "assigneeId" in fields and payload.assigneeId is not None:
        assignee = db.query(User).filter(User.id == payload.assigneeId).first()
        if assignee is None or not is_feedback_team(assignee):
            raise bad("assignee must be on the feedback team")
    if "ticketType" in fields:
        if fb.feedbackType not in (FeedbackType.manual_ui, FeedbackType.manual_backend):
            raise bad("only manual tickets can change type")
        if payload.ticketType not in ("ui", "backend"):
            raise bad("ticketType must be ui or backend")
        new_type = FeedbackType.manual_ui if payload.ticketType == "ui" else FeedbackType.manual_backend
        old_type = ticket_type(fb.feedbackType)
        if new_type != fb.feedbackType:
            _log_event(db, fb.id, current_user.email, "ticketType", old_type, payload.ticketType)
        fb.feedbackType = new_type
        # Area follows the type only while it still mirrors it; a triaged area stays put.
        if fb.area in (None, old_type) and fb.area != payload.ticketType:
            _log_event(db, fb.id, current_user.email, "area", fb.area, payload.ticketType)
            fb.area = payload.ticketType
    if (payload.overdueReason or "").strip():
        _log_event(db, fb.id, current_user.email, "overdue_reason", None, payload.overdueReason.strip())
    updates: Dict[str, Any] = {}
    if "title" in fields:
        updates["title"] = (payload.title or "").strip() or None
    if "body" in fields:
        updates["body"] = payload.body
    if "reviewAfterId" in fields and payload.reviewAfterId is not None:
        if payload.reviewAfterId == fb.id or db.query(SuggestionFeedback.id).filter(
                SuggestionFeedback.id == payload.reviewAfterId).first() is None:
            raise bad("reviewAfterId must be another existing ticket")
    if "reviewTrigger" in fields:
        updates["reviewTrigger"] = (payload.reviewTrigger or "").strip() or None
    for name in ("priority", "area", "assigneeId", "devTargetDate", "verifyStep", "reviewOn", "reviewAfterId"):
        if name in fields:
            updates[name] = getattr(payload, name)
    for name, value in updates.items():
        if getattr(fb, name) != value:
            # body can be long: log that it changed, not its text
            _log_event(db, fb.id, current_user.email, name,
                       None if name == "body" else getattr(fb, name), None if name == "body" else value)
            setattr(fb, name, value)
    db.commit()
    logger.info("feedback_ticket_updated", feedback_id=str(feedback_id), fields=sorted(fields), by=str(current_user.id))
    return SuccessResponse()


@router.get("/{feedback_id}/cases", response_model=List[FeedbackCase])
async def list_ticket_cases(
    feedback_id: UUID,
    _team: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """The ticket's own row, then every case grouped into it (oldest first)."""
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    ticket = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == feedback_id).first()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    rows = [ticket] + (
        db.query(SuggestionFeedback)
        .filter(SuggestionFeedback.groupId == ticket.id)
        .order_by(SuggestionFeedback.createdAt.asc())
        .all()
    )
    users = {u.id: u for u in db.query(User).filter(User.id.in_({r.userId for r in rows})).all()}
    email_ids = {r.emailProcessedId for r in rows if r.emailProcessedId}
    meeting_ids = {r.meetingProcessedId for r in rows if r.meetingProcessedId}
    emails = {e.id: e for e in db.query(EmailProcessed).filter(EmailProcessed.id.in_(email_ids)).all()} if email_ids else {}
    meetings = {m.id: m for m in db.query(MeetingProcessed).filter(MeetingProcessed.id.in_(meeting_ids)).all()} if meeting_ids else {}
    out = []
    for r in rows:
        u = users.get(r.userId)
        e = emails.get(r.emailProcessedId) if r.emailProcessedId else None
        m = meetings.get(r.meetingProcessedId) if r.meetingProcessedId else None
        out.append(FeedbackCase(
            id=r.id, userEmail=u.email if u else None, userName=u.name if u else None,
            feedbackType=r.feedbackType, reasonCategory=r.reasonCategory, reasonText=r.reasonText,
            editDiff=r.editDiff, commitmentId=r.commitmentId,
            emailSubject=e.subject if e else None, meetingName=m.meetingName if m else None,
            createdAt=r.createdAt,
        ))
    return out


@router.post("/{feedback_id}/move-case", response_model=SuccessResponse)
async def move_feedback_case(
    feedback_id: UUID,
    payload: MoveCaseRequest,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Fix a wrong grouping. Moving a case into another ticket re-points it; a null
    target splits it out as its own ticket (New, same createdAt). Moving a ticket that
    has cases brings its cases along."""
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    row = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == feedback_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    target_id = payload.targetTicketId
    if target_id is not None:
        if target_id == row.id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot move a ticket into itself")
        target = db.query(SuggestionFeedback).filter(SuggestionFeedback.id == target_id).first()
        if target is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target ticket not found")
        if target.groupId is not None:
            target_id = target.groupId  # a case was picked: join its ticket
            if target_id == row.id:
                raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Cannot move a ticket into its own case")
    if row.groupId is None and target_id is not None:
        db.query(SuggestionFeedback).filter(SuggestionFeedback.groupId == row.id).update(
            {SuggestionFeedback.groupId: target_id}, synchronize_session=False)
    if row.groupId is not None and target_id is None:
        row.devStatus = "new"
    _log_event(db, row.id, current_user.email, "case_moved", row.groupId, target_id)
    row.groupId = target_id
    db.commit()
    logger.info("feedback_case_moved", feedback_id=str(feedback_id),
                target=str(target_id) if target_id else None, by=str(current_user.id))
    return SuccessResponse()


@router.post("/manual", response_model=FeedbackDashboardRow, status_code=status.HTTP_201_CREATED)
async def create_manual_ticket(
    payload: CreateManualFeedbackRequest,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """A ticket the team files by hand (New feedback form). Lands in New."""
    if payload.ticketType not in ("ui", "backend"):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="ticketType must be ui or backend")
    if payload.priority not in PRIORITIES:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"priority must be one of {PRIORITIES}")
    assignee: Optional[User] = None
    if payload.assigneeId is not None:
        assignee = db.query(User).filter(User.id == payload.assigneeId).first()
        if assignee is None or not is_feedback_team(assignee):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="assignee must be on the feedback team")
    fb = SuggestionFeedback(
        userId=current_user.id,
        feedbackType=FeedbackType.manual_ui if payload.ticketType == "ui" else FeedbackType.manual_backend,
        pipeline="manual",
        area=payload.ticketType,  # ui | backend, validated above
        intakeChannel="web_app",
        title=payload.title.strip(),
        body=payload.body,
        priority=payload.priority,
        assigneeId=payload.assigneeId,
        devTargetDate=payload.devTargetDate,
    )
    db.add(fb)
    db.flush()
    _log_event(db, fb.id, current_user.email, "created", None, "web_app")
    db.commit()
    db.refresh(fb)
    return _build_row(fb, current_user, None, None, assignee)


@router.get("/{feedback_id}/comments", response_model=List[FeedbackCommentOut])
async def list_comments(
    feedback_id: UUID,
    _team: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    rows = (db.query(FeedbackComment, User)
            .outerjoin(User, User.id == FeedbackComment.authorId)
            .filter(FeedbackComment.feedbackId == feedback_id)
            .order_by(FeedbackComment.createdAt.asc()).all())
    return [FeedbackCommentOut(id=c.id, authorId=c.authorId, authorName=(u.name or u.email) if u else None,
                               body=c.body, createdAt=c.createdAt) for c, u in rows]


@router.post("/{feedback_id}/comments", response_model=FeedbackCommentOut, status_code=status.HTTP_201_CREATED)
async def add_comment(
    feedback_id: UUID,
    payload: CreateCommentRequest,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    if db.query(SuggestionFeedback.id).filter(SuggestionFeedback.id == feedback_id).first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback not found")
    c = FeedbackComment(feedbackId=feedback_id, authorId=current_user.id, body=payload.body.strip())
    db.add(c)
    db.commit()
    db.refresh(c)
    return FeedbackCommentOut(id=c.id, authorId=c.authorId, authorName=current_user.name or current_user.email,
                              body=c.body, createdAt=c.createdAt)


@router.get("/{feedback_id}/events", response_model=List[FeedbackEventOut])
async def list_events(
    feedback_id: UUID,
    _team: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Activity log, oldest first. The ticket's createdAt is the implicit first entry."""
    _visible_feedback(db, feedback_id)  # SEC-11: hidden customers stay hidden by id too
    rows = (db.query(FeedbackEvent).filter(FeedbackEvent.feedbackId == feedback_id)
            .order_by(FeedbackEvent.createdAt.asc()).all())
    return [FeedbackEventOut(id=e.id, actor=e.actor, kind=e.kind, fromValue=e.fromValue,
                             toValue=e.toValue, createdAt=e.createdAt) for e in rows]


def _attachment_out(a: FeedbackAttachment) -> FeedbackAttachmentOut:
    return FeedbackAttachmentOut(id=a.id, kind=a.kind, filename=a.filename, mimeType=a.mimeType,
                                 sizeBytes=a.sizeBytes, uploadedBy=a.uploadedBy, createdAt=a.createdAt)


@router.get("/{feedback_id}/attachments", response_model=List[FeedbackAttachmentOut])
async def list_attachments(
    feedback_id: UUID,
    _team: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    _visible_feedback(db, feedback_id)
    rows = (db.query(FeedbackAttachment).filter(FeedbackAttachment.feedbackId == feedback_id)
            .order_by(FeedbackAttachment.createdAt.asc()).all())
    return [_attachment_out(a) for a in rows]


@router.post("/{feedback_id}/attachments", response_model=List[FeedbackAttachmentOut],
             status_code=status.HTTP_201_CREATED)
async def upload_attachments(
    feedback_id: UUID,
    files: List[UploadFile] = File(...),
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Images (PNG, JPEG, GIF, WebP) and videos (mp4, mov, webm) up to FEEDBACK_UPLOAD_MAX_MB each."""
    _visible_feedback(db, feedback_id)
    for f in files:
        if feedback_uploads.attachment_kind(f.content_type) is None:
            raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                                detail=f"{f.filename}: only PNG, JPEG, GIF or WebP images and MP4, MOV or WebM videos")
    saved: List[FeedbackAttachment] = []
    try:
        for f in files:
            att_id = uuid4()
            ext = os.path.splitext(f.filename or "")[1].lower()[:10]
            key = f"{feedback_id}/{att_id}{ext}"
            try:
                size = await feedback_uploads.save_upload(f, key)
            except feedback_uploads.UploadTooLarge:
                raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                    detail=f"{f.filename}: larger than {settings.FEEDBACK_UPLOAD_MAX_MB} MB")
            a = FeedbackAttachment(id=att_id, feedbackId=feedback_id, kind=feedback_uploads.attachment_kind(f.content_type),
                                   filename=(f.filename or f"file{ext}")[:255], mimeType=f.content_type,
                                   sizeBytes=size, storageKey=key, uploadedBy=current_user.id)
            db.add(a)
            saved.append(a)
            _log_event(db, feedback_id, current_user.email, "attachment", None, a.filename)
        db.commit()
    except BaseException:
        # Any failure (too large, disk, DB): no orphan files without a row. The
        # uncommitted rows are dropped with the request session.
        for a in saved:
            feedback_uploads.path_for(a.storageKey).unlink(missing_ok=True)
        raise
    return [_attachment_out(a) for a in saved]


@router.get("/attachments/{attachment_id}")
async def download_attachment(
    attachment_id: UUID,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """The file itself. Authenticated (Bearer), so the web app fetches it as a blob."""
    a = db.query(FeedbackAttachment).filter(FeedbackAttachment.id == attachment_id).first()
    if a is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found")
    fb = _visible_feedback(db, a.feedbackId)
    path = feedback_uploads.path_for(a.storageKey)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File missing from storage")
    log_access(db, actor=current_user, subject_user_id=fb.userId,
               endpoint="GET /api/feedback/attachments/{id}", resource_type="attachment", resource_id=a.id)
    db.commit()
    return FileResponse(path, media_type=a.mimeType, filename=a.filename)


# ============================================================================
# Replay endpoints — re-run a feedback row's stored prompt against an alternate
# Gemini model so the team can A/B "is this a model bottleneck or a prompt
# bottleneck?" without needing the full eval harness.
#
# Storage cost guard: a (parent_invocation, model) pair is cached after the
# first run; subsequent calls return the cached row unless ?force=true.
# ============================================================================


def _find_parent_invocation(
    db: Session,
    feedback: SuggestionFeedback,
    call_site: str,
) -> Optional[ModelInvocation]:
    """Find the production model_invocations row that this feedback row is about.

    For detect_commitments: linked via emailProcessedId or meetingProcessedId.
    Returns the most recent matching production row, or None.
    """
    q = db.query(ModelInvocation).filter(
        ModelInvocation.callSite == call_site,
        ModelInvocation.runType == "production",
        # Purged (SEC-6) or never captured (user not opted in): nothing to replay.
        ModelInvocation.promptText.isnot(None),
    )
    if call_site == "detect_commitments":
        if feedback.emailProcessedId:
            q = q.filter(ModelInvocation.emailProcessedId == feedback.emailProcessedId)
        elif feedback.meetingProcessedId:
            q = q.filter(ModelInvocation.meetingProcessedId == feedback.meetingProcessedId)
        else:
            return None
    else:
        return None
    return q.order_by(desc(ModelInvocation.createdAt)).first()


def _parsed_payload(call_site: str, response_text: Optional[str], commitment: Optional[Commitment]) -> Dict[str, Any]:
    """Run the appropriate response parser and return a JSON-serializable dict for
    the frontend. Returns {} when responseText is None (call failed)."""
    if not response_text:
        return {}
    if call_site == "detect_commitments":
        result = parse_detection_response(response_text)
        return {"commitments": [asdict(c) for c in result.commitments]}
    return {}


def _build_replay_result(invocation: ModelInvocation, commitment: Optional[Commitment]) -> ReplayResult:
    return ReplayResult(
        invocation=ReplayInvocation.model_validate(invocation),
        promptText=invocation.promptText,
        responseText=invocation.responseText,
        parsed=_parsed_payload(invocation.callSite, invocation.responseText, commitment),
    )


@router.get("/replay/models", response_model=ReplayModelsResponse)
async def list_replay_models(
    _current_user: User = Depends(require_feedback_team),
):
    """Whitelist of Gemini models the dashboard's 'Re-run on another model' dropdown can use."""
    return ReplayModelsResponse(models=list(ALLOWED_REPLAY_MODELS))


@router.post("/{feedback_id}/replay", response_model=ReplayResult)
async def replay_feedback(
    feedback_id: UUID,
    payload: ReplayRequest,
    call_site: Literal["detect_commitments"] = Query(
        "detect_commitments",
        description="Which production prompt to replay. Only detection is supported (scoring was removed).",
    ),
    force: bool = Query(False, description="Re-run even if a cached replay row already exists."),
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Re-run the production prompt for this feedback row against an alternate Gemini
    model. Returns the new (or cached) invocation row plus the parsed output."""
    if payload.model not in ALLOWED_REPLAY_MODELS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Model '{payload.model}' not in allowed replay list.",
        )

    feedback = _visible_feedback(db, feedback_id)
    log_access(db, actor=current_user, subject_user_id=feedback.userId, endpoint="POST /api/feedback/{id}/replay",
               resource_type="feedback", resource_id=feedback.id)
    db.commit()

    parent = _find_parent_invocation(db, feedback, call_site)
    if parent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No captured {call_site} invocation found for this feedback row. "
                "Capture began on 2026-05-03; older rows, rows past the retention window and users who have not opted in to prompt capture have no replayable prompt."
            ),
        )

    commitment: Optional[Commitment] = None

    if not force:
        cached = db.query(ModelInvocation).filter(
            ModelInvocation.parentInvocationId == parent.id,
            ModelInvocation.modelName == payload.model,
            ModelInvocation.runType == "manual_replay",
        ).order_by(desc(ModelInvocation.createdAt)).first()
        if cached is not None:
            return _build_replay_result(cached, commitment)

    # Replay verbatim against the requested model.
    response_text: Optional[str] = None
    success = True
    error_message: Optional[str] = None
    model_name = payload.model
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    try:
        gen = _generate(parent.promptText, model_name=payload.model)
        response_text = gen.text
        model_name = gen.model_name
        latency_ms = gen.latency_ms
        prompt_tokens = gen.prompt_tokens
        response_tokens = gen.response_tokens
    except Exception as e:
        success = False
        error_message = str(e)
        logger.warning("Replay generation failed", model=payload.model, error=error_message)

    # Reuse the same prompt-version label as the parent — the prompt text is
    # identical (we resent verbatim), so the version field stays consistent.
    prompt_version = parent.promptVersion or COMMITMENT_DETECTION_PROMPT_VERSION

    new_row = write_invocation_row(
        db,
        user_id=parent.userId,
        call_site=call_site,
        prompt_version=prompt_version,
        prompt_text=parent.promptText,
        response_text=response_text,
        model_name=model_name,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        response_tokens=response_tokens,
        success=success,
        error_message=error_message,
        email_processed_id=parent.emailProcessedId,
        meeting_processed_id=parent.meetingProcessedId,
        commitment_id=parent.commitmentId,
        run_type="manual_replay",
        parent_invocation_id=parent.id,
        triggered_by_user_id=current_user.id,
    )

    if new_row is None:
        # Persistence skipped (MOCK_GEMINI or a savepoint failure). Build an
        # in-memory ReplayInvocation so the user still sees the live result
        # without trying to round-trip through the DB.
        ephemeral = ModelInvocation(
            id=UUID(int=0),
            userId=parent.userId,
            callSite=call_site,
            promptVersion=prompt_version,
            promptText=parent.promptText,
            responseText=response_text,
            modelName=model_name,
            latencyMs=latency_ms,
            promptTokens=prompt_tokens,
            responseTokens=response_tokens,
            runType="manual_replay",
            success=success,
            errorMessage=error_message,
            createdAt=datetime.now(timezone.utc),
        )
        return _build_replay_result(ephemeral, commitment)

    db.commit()
    return _build_replay_result(new_row, commitment)


@router.get("/{feedback_id}/replays", response_model=ReplayListResponse)
async def list_feedback_replays(
    feedback_id: UUID,
    call_site: Literal["detect_commitments"] = Query("detect_commitments"),
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """All cached manual_replay rows for this feedback row, with parsed output inline.
    Loaded lazily by the detail panel."""
    feedback = _visible_feedback(db, feedback_id)
    log_access(db, actor=current_user, subject_user_id=feedback.userId, endpoint="GET /api/feedback/{id}/replays",
               resource_type="feedback", resource_id=feedback.id)
    db.commit()

    parent = _find_parent_invocation(db, feedback, call_site)
    if parent is None:
        return ReplayListResponse(parentInvocationId=None, callSite=call_site, replays=[])

    commitment: Optional[Commitment] = None

    replays = db.query(ModelInvocation).filter(
        ModelInvocation.parentInvocationId == parent.id,
        ModelInvocation.runType == "manual_replay",
    ).order_by(ModelInvocation.createdAt).all()

    return ReplayListResponse(
        parentInvocationId=parent.id,
        callSite=call_site,
        parent=_build_replay_result(parent, commitment),
        replays=[_build_replay_result(r, commitment) for r in replays],
    )


# ============================================================================
# Org-chart validation replay — re-run the captured detection prompt with the
# v2.3 ORG MEMBERS DIRECTORY block injected, so we can confirm that the rows
# marked `not_mine` no longer emit a user_commitment. Read-only relative to
# live data; persists a model_invocations row with runType='orgchart_validation'
# so the result is cached for follow-up viewing.
# ============================================================================


def _count_user_commitments(parsed: Dict[str, Any]) -> int:
    """How many user_commitment atomics the parsed detection response emits.
    Falls back to counting `direction=made` when output_class is missing
    (handles invocations captured before v2.2 composition fields existed)."""
    commitments = parsed.get("commitments") or []
    count = 0
    for c in commitments:
        oc = c.get("output_class")
        if oc == "user_commitment":
            count += 1
        elif oc is None and c.get("direction") == "made":
            count += 1
    return count


@router.post("/{feedback_id}/replay-orgchart", response_model=OrgchartReplayResult)
async def replay_with_orgchart(
    feedback_id: UUID,
    current_user: User = Depends(require_feedback_team),
    db: Session = Depends(get_db),
):
    """Re-run the captured detection prompt for this feedback row with the
    current user's org chart applied. Returns before/after parsed results plus
    the headline `stillEmitsUserCommitment` flag the dashboard uses to grade
    the fix.

    Only meaningful for `detect_commitments` invocations. Validates that the
    upgrade to v2.3 (org-chart-aware Gate 2) actually suppresses the original
    misattribution that the user reported as `not_mine`.
    """
    feedback = _visible_feedback(db, feedback_id)
    log_access(db, actor=current_user, subject_user_id=feedback.userId, endpoint="POST /api/feedback/{id}/replay-orgchart",
               resource_type="feedback", resource_id=feedback.id)
    db.commit()

    parent = _find_parent_invocation(db, feedback, "detect_commitments")
    if parent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No captured detect_commitments invocation for this row. "
                "Capture started 2026-05-03; older feedback has nothing to replay."
            ),
        )

    # Build the new identity block using the feedback row OWNER's current state,
    # not the caller's — the dashboard is team-wide. The org chart looked up here
    # is whatever that owner has uploaded.
    owner = db.query(User).filter(User.id == feedback.userId).first()
    if owner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Feedback owner missing")

    chart = db.query(UserOrgChart).filter(UserOrgChart.userId == owner.id).first()
    if chart is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Feedback owner has no org chart uploaded — replay would be identical to production.",
        )

    user_identity = build_user_identity(owner, db=db)
    # The captured prompt itself contains the source email — feed it as the
    # haystack so thread-resolved member filtering matches the live behavior.
    new_identity_block = _format_user_identity_block(
        user_identity, relevant_text=parent.promptText,
    )
    new_prompt = rewrite_identity_block(parent.promptText, new_identity_block)

    response_text: Optional[str] = None
    success = True
    error_message: Optional[str] = None
    model_name = parent.modelName
    latency_ms: Optional[int] = None
    prompt_tokens: Optional[int] = None
    response_tokens: Optional[int] = None
    try:
        gen = _generate(new_prompt, model_name=parent.modelName)
        response_text = gen.text
        model_name = gen.model_name
        latency_ms = gen.latency_ms
        prompt_tokens = gen.prompt_tokens
        response_tokens = gen.response_tokens
    except Exception as e:
        success = False
        error_message = str(e)
        logger.warning("Orgchart replay generation failed", error=error_message)

    new_row = write_invocation_row(
        db,
        user_id=parent.userId,
        call_site="detect_commitments",
        prompt_version=COMMITMENT_DETECTION_PROMPT_VERSION,
        prompt_text=new_prompt,
        response_text=response_text,
        model_name=model_name,
        latency_ms=latency_ms,
        prompt_tokens=prompt_tokens,
        response_tokens=response_tokens,
        success=success,
        error_message=error_message,
        email_processed_id=parent.emailProcessedId,
        meeting_processed_id=parent.meetingProcessedId,
        commitment_id=parent.commitmentId,
        run_type="orgchart_validation",
        parent_invocation_id=parent.id,
        triggered_by_user_id=current_user.id,
    )

    after_invocation = new_row
    if after_invocation is None:
        # Persistence skipped (MOCK_GEMINI or savepoint issue). Build ephemeral.
        after_invocation = ModelInvocation(
            id=UUID(int=0),
            userId=parent.userId,
            callSite="detect_commitments",
            promptVersion=COMMITMENT_DETECTION_PROMPT_VERSION,
            promptText=new_prompt,
            responseText=response_text,
            modelName=model_name,
            latencyMs=latency_ms,
            promptTokens=prompt_tokens,
            responseTokens=response_tokens,
            runType="orgchart_validation",
            success=success,
            errorMessage=error_message,
            createdAt=datetime.now(timezone.utc),
        )
    else:
        db.commit()

    after_result = _build_replay_result(after_invocation, commitment=None)
    before_result = _build_replay_result(parent, commitment=None)
    still_emits_user = _count_user_commitments(after_result.parsed) > 0

    return OrgchartReplayResult(
        before=before_result,
        after=after_result,
        stillEmitsUserCommitment=still_emits_user,
        orgchartMemberCount=chart.memberCount,
    )
