"""Core user/task/deal models (legacy pipeline + shared user surface)."""


import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
    select,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.crypto import EncryptedText
from app.database import Base

from .enums import (
    CommitmentType,
    ContactSentiment,
    PriorityLevel,
    StakeholderPower,
    TaskSource,
    TaskStatus,
    ThreadStatus,
    UserRole,
)


class User(Base):
    """User model with OAuth tokens and HubSpot integration."""
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=True)
    passwordHash = Column(String, nullable=True)
    role = Column(SQLEnum(UserRole), nullable=False, default=UserRole.standard)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # OAuth tokens
    googleAccessToken = Column(EncryptedText, nullable=True)   # encrypted at rest (app/crypto.py)
    googleRefreshToken = Column(EncryptedText, nullable=True)
    googleTokenExpiry = Column(DateTime(timezone=True), nullable=True)
    # Set when Google is connected, never cleared (tokens go NULL on revoke): "never linked" is this, not token absence.
    googleLinkedAt = Column(DateTime(timezone=True), nullable=True)
    # Address proven by an emailed link or by Google. REQUIRE_EMAIL_VERIFICATION gates password login on it.
    emailVerifiedAt = Column(DateTime(timezone=True), nullable=True)

    # HubSpot integration
    hubspotApiKey = Column(EncryptedText, nullable=True)
    hubspotPortalId = Column(String, nullable=True)

    # Per-user default due date for waiting-ons (manual add dialog + Awaiting soft estimate).
    # NULL = unset → default 7 days; 0 = off (no default / "N/A"); N>0 = N calendar days.
    # See effective_default_due_days() for the resolution.
    waitingOnDefaultDueDays = Column(Integer, nullable=True)
    # Analytics load chart: hours per working day the user can commit. NULL = default 6.
    dailyCapacityHours = Column(Integer, nullable=True)

    # v2.2 Detection Fixes — User Identity (Gate 2 anchor)
    displayName = Column(String, nullable=True)
    nameVariations = Column(JSONB, nullable=True)        # list[str]
    emailAliases = Column(JSONB, nullable=True)          # list[str]
    organizationDomains = Column(JSONB, nullable=True)   # list[str]; supersedes settings["org_domains"]
    # Project Architecture — company membership, set lazily by the shadow people sync.
    organizationId = Column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)

    # v2.2 Detection Fixes — Sent-folder backfill state for sender_reply_history index
    sentBackfillStatus = Column(String(20), nullable=True)  # pending | running | complete | failed
    sentBackfillCompletedAt = Column(DateTime(timezone=True), nullable=True)

    # Settings
    settings = Column(JSON, nullable=True)
    # SEC-6: opt-in to storing prompt/response text of this user's model calls (training
    # and feedback replay). Off for new users; the migration turned it on for existing
    # internal users. When off, model_invocations rows keep metadata only.
    promptCaptureOptIn = Column(Boolean, nullable=False, default=False, server_default="false")

    # Relationships
    tasks = relationship("Task", back_populates="user", cascade="all, delete-orphan")
    suggestions = relationship("AISuggestion", back_populates="user", cascade="all, delete-orphan")
    recaps = relationship("DailyRecap", back_populates="user", cascade="all, delete-orphan")
    dealContexts = relationship("DealContext", back_populates="user", cascade="all, delete-orphan")
    executionTelemetry = relationship("ExecutionTelemetry", back_populates="user", cascade="all, delete-orphan")
    emailsProcessed = relationship("EmailProcessed", back_populates="user", cascade="all, delete-orphan")
    meetingsProcessed = relationship("MeetingProcessed", back_populates="user", cascade="all, delete-orphan")
    # New relationships for deal intelligence
    contacts = relationship("Contact", back_populates="user", cascade="all, delete-orphan")
    threadSummaries = relationship("ThreadSummary", back_populates="user", cascade="all, delete-orphan")
    # Commitment architecture relationships
    accounts = relationship("Account", back_populates="user", cascade="all, delete-orphan")
    contexts = relationship("Context", back_populates="user", cascade="all, delete-orphan")
    commitments = relationship("Commitment", back_populates="user", cascade="all, delete-orphan")
    personEntities = relationship("PersonEntity", back_populates="user", cascade="all, delete-orphan")
    responsibilityProfile = relationship("UserResponsibilityProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    senderReplyHistory = relationship("SenderReplyHistory", back_populates="user", cascade="all, delete-orphan")


# Emails are stored lowercased (app.auth.normalize_email); the DB refuses case variants.
Index("uq_users_email_lower", func.lower(User.email), unique=True)


class AuthSession(Base):
    """A signed-in device (web browser or Chrome extension). Access JWTs name it (`sid`) and
    live minutes; the refresh token renews them and is stored only as a SHA-256 hash.
    Revoking the row logs that device out at its next request (app/sessions.py)."""
    __tablename__ = "auth_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    client = Column(String(16), nullable=False)  # "web" | "extension"
    refreshTokenHash = Column(String(64), nullable=False, unique=True)
    # Previous refresh hash, accepted for REFRESH_GRACE after rotation: two tabs (or a retry)
    # presenting the same cookie at once must not sign the user out.
    prevRefreshTokenHash = Column(String(64), nullable=True, index=True)
    rotatedAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    lastUsedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expiresAt = Column(DateTime(timezone=True), nullable=False)
    revokedAt = Column(DateTime(timezone=True), nullable=True)


class RetiredRefreshToken(Base):
    """SHA-256 of a refresh token that was rotated out. Presenting one again after the grace
    window is a replay: the session (token family) is revoked (app/sessions.py)."""
    __tablename__ = "retired_refresh_tokens"

    tokenHash = Column(String(64), primary_key=True)
    sessionId = Column(UUID(as_uuid=True), ForeignKey("auth_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    retiredAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class EmailVerificationToken(Base):
    """Single-use email verification link (app/email_verification.py). Only the SHA-256 is stored."""
    __tablename__ = "email_verification_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tokenHash = Column(String(64), nullable=False, unique=True)
    expiresAt = Column(DateTime(timezone=True), nullable=False)
    usedAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Task(Base):
    """Task model with deal context and positioning."""
    __tablename__ = "tasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    priority = Column(Integer, nullable=False, default=50)
    status = Column(SQLEnum(TaskStatus), nullable=False)
    estimatedMinutes = Column(Integer, nullable=True)
    dueDate = Column(DateTime(timezone=True), nullable=True)
    reminderDate = Column(DateTime(timezone=True), nullable=True)
    completedAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    # Analytics (docs/specs/analytics): the first due date the task ever had — never moved
    # after that, so on-time is judged against the original promise. Set by the hook below.
    originalDueDate = Column(DateTime(timezone=True), nullable=True)
    # Status right before the task became completed (cleared on reopen), so a done task
    # still knows its lane: "pending" = waiting-on, anything else = mine. Set by the hook below.
    completedFromStatus = Column(String(20), nullable=True)

    source = Column(SQLEnum(TaskSource), nullable=True)
    sourceRef = Column(String, nullable=True)
    sourceId = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    contextReasoning = Column(Text, nullable=True)

    # Deal context (HubSpot)
    dealId = Column(String, nullable=True)
    dealValue = Column(Float, nullable=True)
    dealStage = Column(String, nullable=True)

    # User-attached external link (e.g. HubSpot record, Google Doc)
    link = Column(String(2048), nullable=True)
    linkLabel = Column(String(120), nullable=True)

    # User-assigned functional area (Deals, Travel, Logistics, Marketing, Internal)
    category = Column(String(80), nullable=True)

    # Position for drag-and-drop
    position = Column(Integer, nullable=False, default=0)

    # Manual agenda ordering (replaces AI priority scoring). NULL = unordered
    # ("N/A" / lives in the dashboard "to order" queue). Kept roughly 1..N per
    # user across active root tasks; the displayed "#" is the frontend rank over
    # this (so gaps from deletes are harmless). Distinct from `position` (legacy
    # per-status drag order) and `childPosition` (subtask order).
    agendaOrder = Column(Integer, nullable=True)

    # Hierarchy: parent-child nesting
    parentId = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    childPosition = Column(Integer, nullable=False, default=0)

    # Commitment architecture (columns exist in DB from migration 027fc)
    commitmentType = Column(SQLEnum(CommitmentType, name="commitmenttype", create_type=False), nullable=True)
    flags = Column(JSONB, nullable=True)

    # Source commitment for tasks accepted via the new pipeline
    commitmentId = Column(UUID(as_uuid=True), nullable=True)

    # Relationships
    user = relationship("User", back_populates="tasks")
    subtasks = relationship("SubTask", back_populates="task", cascade="all, delete-orphan")
    telemetry = relationship("ExecutionTelemetry", back_populates="task", cascade="all, delete-orphan")
    children = relationship("Task", back_populates="parent", foreign_keys=[parentId])
    parent = relationship("Task", back_populates="children", remote_side="Task.id", foreign_keys=[parentId])

    # Indexes
    __table_args__ = (
        Index("idx_task_user_status", "userId", "status"),
        Index("idx_task_user_priority", "userId", "priority"),
        Index("idx_task_user_due_date", "userId", "dueDate"),
        Index("idx_task_user_created", "userId", "createdAt"),
        Index("idx_task_deal_id", "dealId"),
        Index("idx_task_status_priority", "status", "priority"),
        Index("idx_task_parent_id", "userId", "parentId"),
        Index("idx_task_commitment", "commitmentId"),
        Index("idx_task_category", "userId", "category"),
        Index("idx_task_user_agenda", "userId", "agendaOrder"),
    )


def _status_value(v):
    return getattr(v, "value", v)


def stamp_task_analytics_fields(task: "Task", connection=None) -> None:
    """Keep `originalDueDate` and `completedFromStatus` current (docs/specs/analytics).

    Runs before every ORM insert/update of a Task, so every write path is covered without
    touching the routes. Bulk `query.update()` bypasses it; none of those touch dueDate or
    status today."""
    if task.originalDueDate is None and task.dueDate is not None:
        task.originalDueDate = task.dueDate
    state = inspect(task)
    if state.persistent:
        hist = state.attrs.status.history
        if not hist.has_changes():
            return
        if hist.deleted:
            old = _status_value(hist.deleted[0])
        elif connection is not None:
            # Status was set while expired (e.g. after commit) without a read first, so the
            # ORM has no old value; read the stored one or the lane would be lost.
            old = _status_value(connection.execute(
                select(Task.__table__.c.status).where(Task.__table__.c.id == task.id)).scalar())
        else:
            old = None
    else:
        old = None
    new = _status_value(task.status)
    if new == TaskStatus.completed.value:
        if old is not None and old != TaskStatus.completed.value:
            task.completedFromStatus = old
    else:
        task.completedFromStatus = None


@event.listens_for(Task, "before_insert")
def _task_before_insert(mapper, connection, target):  # noqa: ARG001
    stamp_task_analytics_fields(target)


@event.listens_for(Task, "before_update")
def _task_before_update(mapper, connection, target):  # noqa: ARG001
    stamp_task_analytics_fields(target, connection)


class SubTask(Base):
    """Subtask model."""
    __tablename__ = "subtasks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    taskId = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    completed = Column(Boolean, nullable=False, default=False)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    task = relationship("Task", back_populates="subtasks")

    __table_args__ = (
        Index("idx_subtask_task", "taskId"),
    )


class AISuggestion(Base):
    """AI-generated task suggestions with deal context."""
    __tablename__ = "ai_suggestions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    suggestedPriority = Column(Integer, nullable=False, default=50)
    estimatedMinutes = Column(Integer, nullable=False)
    source = Column(SQLEnum(TaskSource), nullable=False, default=TaskSource.email)
    sourceRef = Column(String, nullable=False)
    sourceId = Column(String, nullable=True)
    suggestedStatus = Column(SQLEnum(TaskStatus), nullable=False)
    suggestedDueDate = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    isQuickTask = Column(Boolean, nullable=False, default=False)
    dismissedAt = Column(DateTime(timezone=True), nullable=True)
    acceptedAt = Column(DateTime(timezone=True), nullable=True)
    expiredAt = Column(DateTime(timezone=True), nullable=True)
    expiryReason = Column(String(30), nullable=True)  # 'read_no_action' | 'unread_aged'

    # Deal context
    dealId = Column(String, nullable=True)
    dealValue = Column(Float, nullable=True)
    dealStage = Column(String, nullable=True)

    # Priority system (P0-P4)
    priorityLevel = Column(SQLEnum(PriorityLevel), nullable=True)
    urgencyScore = Column(Integer, nullable=True)
    importanceScore = Column(Integer, nullable=True)
    priorityExplanation = Column(Text, nullable=True)
    extractedSignals = Column(JSONB, nullable=True)  # Array of extracted signals

    # Commitment architecture (columns exist in DB from migration 027fc)
    commitmentType = Column(SQLEnum(CommitmentType, name="commitmenttype", create_type=False), nullable=True)
    flags = Column(JSONB, nullable=True)

    # Relationships
    user = relationship("User", back_populates="suggestions")

    # Indexes and constraints
    __table_args__ = (
        Index("idx_suggestion_user_dismissed", "userId", "dismissedAt"),
        Index("idx_suggestion_user_accepted", "userId", "acceptedAt"),
        Index("idx_suggestion_user_expired", "userId", "expiredAt"),
        Index("idx_suggestion_priority_level", "priorityLevel"),
        # Prevent duplicate suggestions from the same email/source+title per user.
        # Multiple distinct action items from the same email are allowed (different titles).
        # If the same email is re-processed, the same title is rejected by the DB.
        UniqueConstraint("userId", "sourceId", "title", name="uq_suggestion_user_source_title"),
    )


class DailyRecap(Base):
    """Daily activity recap model."""
    __tablename__ = "daily_recaps"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    date = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    tasksCompleted = Column(Integer, nullable=False, default=0)
    tasksCreated = Column(Integer, nullable=False, default=0)
    suggestionsAccepted = Column(Integer, nullable=False, default=0)
    suggestionsDismissed = Column(Integer, nullable=False, default=0)
    timeSpent = Column(Integer, nullable=False, default=0)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="recaps")

    # Indexes
    __table_args__ = (
        UniqueConstraint("userId", "date", name="uq_daily_recap_user_date"),
        Index("idx_daily_recap_user_date", "userId", "date"),
    )


class DealContext(Base):
    """HubSpot deal context model with rolling snapshot."""
    __tablename__ = "deal_contexts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    dealId = Column(String, unique=True, nullable=False)
    dealName = Column(String, nullable=False)
    dealValue = Column(Float, nullable=True)
    dealStage = Column(String, nullable=True)
    lastActivityAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Rolling Deal Snapshot (bounded context ~1500-2000 tokens)
    snapshot = Column(JSONB, nullable=True)
    snapshotVersion = Column(Integer, nullable=False, default=0)
    tokenCount = Column(Integer, nullable=True)
    lastCompressedAt = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    user = relationship("User", back_populates="dealContexts")
    contacts = relationship("Contact", back_populates="deal", cascade="all, delete-orphan")
    threadSummaries = relationship("ThreadSummary", back_populates="deal", cascade="all, delete-orphan")

    # Indexes
    __table_args__ = (
        Index("idx_deal_context_user", "userId"),
        Index("idx_deal_context_snapshot_version", "snapshotVersion"),
    )


class ExecutionTelemetry(Base):
    """User action telemetry model."""
    __tablename__ = "execution_telemetry"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    taskId = Column(UUID(as_uuid=True), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True)
    suggestionId = Column(UUID(as_uuid=True), nullable=True)
    commitmentId = Column(UUID(as_uuid=True), nullable=True)  # Set when telemetry originates from new pipeline
    action = Column(String, nullable=False)
    estimatedMinutes = Column(Integer, nullable=True)
    actualMinutes = Column(Integer, nullable=True)
    priority = Column(Integer, nullable=True)
    status = Column(SQLEnum(TaskStatus), nullable=True)
    telemetry_metadata = Column(JSON, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="executionTelemetry")
    task = relationship("Task", back_populates="telemetry")

    # Indexes
    __table_args__ = (
        Index("idx_telemetry_user_created", "userId", "createdAt"),
        Index("idx_telemetry_task", "taskId"),
    )


class EmailProcessed(Base):
    """Email processing log model."""
    __tablename__ = "emails_processed"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    emailId = Column(String, unique=True, nullable=False)
    threadId = Column(String, nullable=True)
    subject = Column(String, nullable=False)
    from_ = Column("from", String, nullable=False)
    processedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    actionItemsExtracted = Column(Integer, nullable=False, default=0)

    # Kill-filter verdict audit — read by the L1 replay suite as its oracle and
    # by ops when debugging "why was this email skipped".
    killFilterRule = Column(String(5), nullable=True)
    killFilterPassed = Column(Boolean, nullable=True)

    # Read-state tracking (migration 007)
    isRead = Column(Boolean, nullable=False, default=False)
    readAt = Column(DateTime(timezone=True), nullable=True)
    lastReadCheckAt = Column(DateTime(timezone=True), nullable=True)

    # Completion Detection: discriminates inbox-poll rows from sent-poll rows
    # so the two scan branches dedup independently. "inbox" (default) or "sent".
    kind = Column(String(10), nullable=False, server_default="inbox")

    # Relationships
    user = relationship("User", back_populates="emailsProcessed")

    # Indexes
    __table_args__ = (
        Index("idx_email_processed_user_date", "userId", "processedAt"),
        Index("idx_email_user_isread", "userId", "isRead"),
        Index("idx_email_user_thread", "userId", "threadId"),
    )


class MeetingProcessed(Base):
    """Meeting processing log model."""
    __tablename__ = "meetings_processed"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    meetingId = Column(String, unique=True, nullable=False)
    meetingName = Column(String, nullable=False)
    transcript = Column(Text, nullable=True)
    processedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    actionItemsExtracted = Column(Integer, nullable=False, default=0)

    # Relationships
    user = relationship("User", back_populates="meetingsProcessed")

    # Indexes
    __table_args__ = (
        Index("idx_meeting_processed_user_date", "userId", "processedAt"),
    )


class Contact(Base):
    """Contact/stakeholder model for deal tracking."""
    __tablename__ = "contacts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    dealContextId = Column(UUID(as_uuid=True), ForeignKey("deal_contexts.id", ondelete="CASCADE"), nullable=True)
    dealId = Column(String, nullable=True)  # HubSpot deal ID for easy lookup
    email = Column(String, nullable=False)
    name = Column(String, nullable=True)
    company = Column(String, nullable=True)
    title = Column(String, nullable=True)
    inferredRole = Column(String, nullable=True)  # "technical", "procurement", "executive"
    powerLevel = Column(SQLEnum(StakeholderPower), nullable=False, default=StakeholderPower.unknown)
    sentiment = Column(SQLEnum(ContactSentiment), nullable=False, default=ContactSentiment.neutral)
    lastContactAt = Column(DateTime(timezone=True), nullable=True)
    totalInteractions = Column(Integer, nullable=False, default=0)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="contacts")
    deal = relationship("DealContext", back_populates="contacts")

    # Indexes
    __table_args__ = (
        UniqueConstraint("userId", "email", name="uq_contact_user_email"),
        Index("idx_contact_user", "userId"),
        Index("idx_contact_deal", "dealId"),
        Index("idx_contact_email", "email"),
    )


class ThreadSummary(Base):
    """Email thread summary for conversation memory."""
    __tablename__ = "thread_summaries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    dealContextId = Column(UUID(as_uuid=True), ForeignKey("deal_contexts.id", ondelete="CASCADE"), nullable=True)
    dealId = Column(String, nullable=True)  # HubSpot deal ID for easy lookup
    threadId = Column(String, unique=True, nullable=False)
    subject = Column(String, nullable=False)
    summary = Column(Text, nullable=True)
    pendingAction = Column(Text, nullable=True)
    status = Column(SQLEnum(ThreadStatus), nullable=False, default=ThreadStatus.active)
    participants = Column(JSONB, nullable=True)  # Array of email addresses
    lastMessageAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="threadSummaries")
    deal = relationship("DealContext", back_populates="threadSummaries")

    # Indexes
    __table_args__ = (
        Index("idx_thread_summary_user", "userId"),
        Index("idx_thread_summary_deal", "dealId"),
        Index("idx_thread_summary_status", "status"),
    )


