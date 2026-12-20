"""Feedback capture + LLM invocation records (eval scoring)."""


import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Sequence,
    String,
    Text,
    and_,
    event,
    or_,
    select,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.sql import func

from app.config import settings
from app.database import Base

from .enums import (
    CommitmentType,
    FailureStage,
    FeedbackType,
)

_TICKET_SEQ = Sequence("feedback_ticket_seq")


class SuggestionFeedback(Base):
    """User feedback on AI suggestions. Captures dismiss reasons, pre-accept edit diffs,
    and false-negative reports (emails/meetings where a commitment was missed)."""
    __tablename__ = "suggestion_feedback"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Short id shown as FB-<n> (quotable in Slack / PRs); DB sequence feedback_ticket_seq.
    ticketNumber = Column(Integer, _TICKET_SEQ, server_default=_TICKET_SEQ.next_value(), nullable=False, unique=True)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    feedbackType = Column(SQLEnum(FeedbackType, name="feedbacktype"), nullable=False)

    suggestionId = Column(UUID(as_uuid=True), ForeignKey("ai_suggestions.id", ondelete="CASCADE"), nullable=True)
    emailProcessedId = Column(UUID(as_uuid=True), ForeignKey("emails_processed.id", ondelete="CASCADE"), nullable=True)
    meetingProcessedId = Column(UUID(as_uuid=True), ForeignKey("meetings_processed.id", ondelete="CASCADE"), nullable=True)

    reasonCategory = Column(String, nullable=True)
    reasonText = Column(Text, nullable=True)

    editDiff = Column(JSONB, nullable=True)
    originalSuggestion = Column(JSONB, nullable=True)

    commitmentType = Column(SQLEnum(CommitmentType, name="commitmenttype", create_type=False), nullable=True)
    flags = Column(JSONB, nullable=True)
    failureStage = Column(SQLEnum(FailureStage, name="failurestage"), nullable=True)

    # Pipeline provenance — distinguishes legacy AISuggestion feedback from new Commitment feedback
    pipeline = Column(String(40), nullable=False, server_default="commitment_v1")
    commitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="SET NULL"), nullable=True)

    # Feedback tracker (docs/specs/feedback-tracker/; never shown in the end-user
    # extension UI). devStatus: new | in_progress | discuss | long_term | verifying |
    # done | archived (feedback_helpers.DEV_STATUSES). Plain String like reasonCategory —
    # values validated at the PATCH endpoint. devStatusBy = marker's email, "auto"
    # (capture-time no-fix reason), or "backfill" (pre-Sep-2026 migration).
    devStatus = Column(String(20), nullable=False, server_default="new")
    devStatusAt = Column(DateTime(timezone=True), nullable=True)
    devStatusBy = Column(String, nullable=True)
    devTargetDate = Column(Date, nullable=True)
    devStartDate = Column(Date, nullable=True)  # first move to in_progress; cleared on back-to-new
    completedAt = Column(DateTime(timezone=True), nullable=True)  # entered done / archived
    resolutionNote = Column(Text, nullable=True)  # required to enter done / archived
    verifyStep = Column(String(20), nullable=True)  # internal | founders | beta | everyone
    # Long Term review (spec decision 008): reviewOn is required on entering long_term;
    # reviewTrigger = free-text "bring back when"; reviewAfterId = a ticket whose Done /
    # Archived resurfaces this one early.
    reviewOn = Column(Date, nullable=True)
    reviewTrigger = Column(Text, nullable=True)
    reviewAfterId = Column(UUID(as_uuid=True), ForeignKey("suggestion_feedback.id", ondelete="SET NULL"), nullable=True)

    # Ticket fields. title/body: manual tickets (system rows derive a display title).
    title = Column(String(200), nullable=True)
    body = Column(Text, nullable=True)
    intakeChannel = Column(String(30), nullable=True)  # web_app | canny_import | NULL = from pipeline
    priority = Column(String(10), nullable=False, server_default="med")  # low | med | high
    # Where the fix lives, set by the team at triage (feedback_helpers.AREAS); NULL = untagged.
    # The feature a row came from is `pipeline`, set by the write path.
    area = Column(String(20), nullable=True)
    assigneeId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    # Grouping: a case points at the ticket it joined; NULL = this row is a ticket.
    groupId = Column(UUID(as_uuid=True), ForeignKey("suggestion_feedback.id", ondelete="SET NULL"), nullable=True)
    # Edits only: the user flagged "Togi should have known this". Unflagged edits are
    # kept as test data but never shown on the board.
    userFlagged = Column(Boolean, nullable=True)

    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_feedback_user_created", "userId", "createdAt"),
        Index("idx_feedback_type", "feedbackType"),
        Index("idx_feedback_failure_stage", "failureStage"),
        Index("idx_feedback_commitment_type", "commitmentType"),
        Index("idx_feedback_suggestion", "suggestionId"),
        Index("idx_feedback_email", "emailProcessedId"),
        Index("idx_feedback_pipeline_created", "pipeline", "createdAt"),
        Index("idx_feedback_commitment", "commitmentId"),
        Index("idx_feedback_group", "groupId"),
        Index("idx_feedback_assignee", "assigneeId"),
    )


class FeedbackComment(Base):
    """A comment on a feedback ticket (team dashboard only)."""
    __tablename__ = "feedback_comments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feedbackId = Column(UUID(as_uuid=True), ForeignKey("suggestion_feedback.id", ondelete="CASCADE"), nullable=False)
    authorId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    body = Column(Text, nullable=False)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("idx_feedback_comments_feedback", "feedbackId", "createdAt"),)


class FeedbackAttachment(Base):
    """A screenshot or screen recording on a ticket. Bytes live on disk under
    settings.FEEDBACK_UPLOAD_DIR at storageKey (services/feedback_uploads.py)."""
    __tablename__ = "feedback_attachments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feedbackId = Column(UUID(as_uuid=True), ForeignKey("suggestion_feedback.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(10), nullable=False)  # image | video
    filename = Column(String(255), nullable=False)
    mimeType = Column(String(100), nullable=False)
    sizeBytes = Column(BigInteger, nullable=False)
    storageKey = Column(String(255), nullable=False)
    uploadedBy = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("idx_feedback_attachments_feedback", "feedbackId"),)


class FeedbackEvent(Base):
    """Activity log: one row per change to a ticket (status, field, case move, file).
    actor = email, or "togi" for system changes."""
    __tablename__ = "feedback_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feedbackId = Column(UUID(as_uuid=True), ForeignKey("suggestion_feedback.id", ondelete="CASCADE"), nullable=False)
    actor = Column(String, nullable=True)
    kind = Column(String(30), nullable=False)  # created | status | <field name> | case_moved | attachment | flagged
    fromValue = Column(Text, nullable=True)
    toValue = Column(Text, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("idx_feedback_events_feedback", "feedbackId", "createdAt"),)


# Reasons that mean "nothing for the dev to fix" — an explicit skip / acknowledgement from
# any client (extension trash, dialog Skip, empty dismiss body, closure-surface deletes, web
# review-queue dismiss). The row still exists for calibration but lands PRE-TRIAGED
# (devStatus=archived, devStatusBy="auto", fixed resolution note) so it never enters the
# New queue or its 2-working-day limit. Applied on INSERT for every writer — one place, covers future clients.
AUTO_NO_ACTION_REASONS = frozenset({
    "no_dev_attention",
    "closure_suggestion_dismissed",
    "dependency_dismissed",
    "fulfilled_notice_dismissed",
    "review_queue_dismiss",
})


AUTO_ARCHIVE_NOTE = "Known no-fix case. Archived automatically."

# Grouping (spec decision 004): a new implicit case joins the open ticket with the same
# group key instead of opening its own. Dismiss-family rows key on (pipeline, reason);
# flagged edits key on (pipeline, edited fields) and are grouped when flagged. Missed
# commitments, manual tickets and the catch-all reasons are never grouped.
_DISMISS_FAMILY = ("dismiss", "reject", "undo", "reopen")
_UNGROUPED_REASONS = frozenset({None, "", "other"})
_CLOSED = ("done", "archived")


def _type_value(t) -> str:
    return t.value if hasattr(t, "value") else str(t)


def group_key_conditions(fb) -> Optional[list]:
    """SQL conditions selecting candidate rows in the same group as `fb`, or None if `fb`
    never groups. Edits also need the same set of edited fields (checked in Python)."""
    t = _type_value(fb.feedbackType)
    pipeline = fb.pipeline or "commitment_v1"
    if t in _DISMISS_FAMILY:
        if fb.reasonCategory in _UNGROUPED_REASONS:
            return None
        return [
            SuggestionFeedback.feedbackType.in_(_DISMISS_FAMILY),
            SuggestionFeedback.pipeline == pipeline,
            SuggestionFeedback.reasonCategory == fb.reasonCategory,
        ]
    if t == "edit" and fb.userFlagged and fb.editDiff:
        return [
            SuggestionFeedback.feedbackType == FeedbackType.edit,
            SuggestionFeedback.pipeline == pipeline,
            SuggestionFeedback.userFlagged.is_(True),
        ]
    return None


def ticket_criteria():
    """SQL: rows that are tickets on the board. Excludes grouped cases and edits the
    user did not flag (spec decision 003: kept as test data, never shown)."""
    return and_(
        SuggestionFeedback.groupId.is_(None),
        or_(SuggestionFeedback.feedbackType != FeedbackType.edit, SuggestionFeedback.userFlagged.is_(True)),
    )


def find_group_ticket(bind, fb) -> Optional[uuid.UUID]:
    """Id of the open ticket `fb` should join (oldest first), or None.
    `bind` = Session or Connection."""
    conds = group_key_conditions(fb)
    if conds is None:
        return None
    q = (
        select(SuggestionFeedback.id, SuggestionFeedback.editDiff)
        .where(*conds,
               SuggestionFeedback.groupId.is_(None),
               SuggestionFeedback.devStatus.notin_(_CLOSED))
        .order_by(SuggestionFeedback.createdAt.asc())
        .limit(200)
    )
    if getattr(fb, "id", None) is not None:
        q = q.where(SuggestionFeedback.id != fb.id)
    rows = bind.execute(q).all()
    if _type_value(fb.feedbackType) != "edit":
        return rows[0][0] if rows else None
    fields = set(fb.editDiff)
    return next((rid for rid, diff in rows if set(diff or {}) == fields), None)


@event.listens_for(SuggestionFeedback, "before_insert")
def _auto_triage_skip_rows(mapper, connection, target):  # noqa: ARG001
    # `confirm` rows = the user agreed with Togi, or a system seed on auto-close (kept only
    # so a later reopen forms a correction pair). Never a dev ticket — same call the
    # Sep-2026 backfill made (confirm -> archived).
    no_action = (
        target.reasonCategory in AUTO_NO_ACTION_REASONS
        or target.feedbackType in (FeedbackType.confirm, "confirm")
    )
    if no_action and target.devStatus in (None, "new"):
        now = datetime.now(timezone.utc)
        target.devStatus = "archived"
        target.devStatusAt = now
        target.devStatusBy = "auto"
        target.completedAt = now
        target.resolutionNote = AUTO_ARCHIVE_NOTE
        return
    # Edits: until FEEDBACK_EDIT_FLAG_REQUIRED is on (the extension ships the flag icon),
    # every edit is a ticket as before; after that, only POST /feedback/flag-edit makes one.
    if _type_value(target.feedbackType) == "edit" and target.userFlagged is None:
        target.userFlagged = not settings.FEEDBACK_EDIT_FLAG_REQUIRED
    if target.groupId is None and target.devStatus in (None, "new"):
        target.groupId = find_group_ticket(connection, target)

class ModelInvocation(Base):
    """Captures the rendered prompt + raw response for every Gemini call we want to mine
    later (commitment detection, priority scoring). Joined to suggestion_feedback via
    commitmentId or emailProcessedId to build training pairs for fine-tuning, and to
    parent invocations via parentInvocationId for replay/A-B comparison rows."""
    __tablename__ = "model_invocations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    # 80: "counterparty_evaluator.responsibility_gate" (42 chars) overflowed the
    # original 40 — those invocation rows silently failed to insert.
    callSite = Column(String(80), nullable=False)
    promptVersion = Column(String(40), nullable=False)

    # NULL once purged (SEC-6 retention) or when the user has not opted in to prompt capture.
    promptText = Column(Text, nullable=True)
    responseText = Column(Text, nullable=True)

    emailProcessedId = Column(UUID(as_uuid=True), ForeignKey("emails_processed.id", ondelete="SET NULL"), nullable=True)
    meetingProcessedId = Column(UUID(as_uuid=True), ForeignKey("meetings_processed.id", ondelete="SET NULL"), nullable=True)
    commitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="SET NULL"), nullable=True)

    success = Column(Boolean, nullable=False, default=True, server_default="true")
    errorMessage = Column(Text, nullable=True)

    modelName = Column(String(80), nullable=True)
    latencyMs = Column(Integer, nullable=True)
    promptTokens = Column(Integer, nullable=True)
    responseTokens = Column(Integer, nullable=True)

    runType = Column(String(20), nullable=False, default="production", server_default="production")
    parentInvocationId = Column(UUID(as_uuid=True), ForeignKey("model_invocations.id", ondelete="SET NULL"), nullable=True)
    triggeredByUserId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)

    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_mi_user_created", "userId", "createdAt"),
        Index("idx_mi_callsite_version", "callSite", "promptVersion", "createdAt"),
        Index("idx_mi_commitment", "commitmentId"),
        Index("idx_mi_email_processed", "emailProcessedId"),
        Index("idx_mi_meeting_processed", "meetingProcessedId"),
        Index("idx_mi_parent", "parentInvocationId"),
    )
