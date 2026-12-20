"""Auth, user, task, subtask, suggestion + feedback request/response schemas."""


from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import (
    FeedbackType,
    PriorityLevel,
    TaskSource,
    TaskStatus,
    UserRole,
)
from app.password_policy import validate_password

from .intelligence import (
    ExtractedSignal,
)


class UserResponse(BaseModel):
    """User response schema."""
    id: UUID
    email: str
    name: Optional[str] = None
    role: UserRole
    createdAt: datetime
    hasGoogleConnected: bool = False
    # Password account vs Google-only: decides which re-auth the delete dialog asks for.
    hasPassword: bool = False
    # Per-user default due for waiting-ons (raw stored value; NULL=unset→7, 0=off, N=N days).
    waitingOnDefaultDueDays: Optional[int] = None
    # Analytics load chart capacity, hours per working day (NULL = default 6).
    dailyCapacityHours: Optional[int] = None
    # SEC-6: user opted in to storing prompt text of their model calls (training/replay).
    promptCaptureOptIn: bool = False

    class Config:
        from_attributes = True


class DeleteAccountRequest(BaseModel):
    """Re-auth for DELETE /api/auth/me: `password` (password accounts) or `confirm` (Google-only)."""
    password: Optional[str] = None
    confirm: Optional[str] = None


class UpdateMeRequest(BaseModel):
    """Editable per-user settings (PATCH /api/auth/me). Only fields present in the body change."""
    waitingOnDefaultDueDays: Optional[int] = None
    dailyCapacityHours: Optional[int] = None  # 1-16, null = back to default 6
    promptCaptureOptIn: Optional[bool] = None


class RegisterRequest(BaseModel):
    """User registration request."""
    email: EmailStr
    password: str
    name: Optional[str] = None
    role: Optional[UserRole] = UserRole.standard

    @field_validator("password")
    @classmethod
    def _password_policy(cls, v: str) -> str:
        return validate_password(v)  # min length + common-password blocklist (app/password_policy.py)


class RegisterResponse(BaseModel):
    """Same body for a new and an already-registered email, so it cannot reveal which."""
    status: str = "ok"
    verificationRequired: bool


class VerifyEmailRequest(BaseModel):
    token: str


class ResendVerificationRequest(BaseModel):
    email: EmailStr


class LoginRequest(BaseModel):
    """User login request."""
    email: EmailStr
    password: str = Field(..., max_length=1024)  # generous: only bounds abusive bodies


class AuthResponse(BaseModel):
    """Authentication response."""
    user: UserResponse
    token: str


# SubTask schemas
class SubTaskResponse(BaseModel):
    """SubTask response schema."""
    id: UUID
    taskId: UUID
    title: str
    completed: bool
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CreateSubTaskRequest(BaseModel):
    """Create subtask request."""
    title: str


class UpdateSubTaskRequest(BaseModel):
    """Update subtask request."""
    title: Optional[str] = None
    completed: Optional[bool] = None


# Task schemas
class BlockerInfo(BaseModel):
    """Awaiting/pending blocker metadata stored in Task.flags JSONB."""
    text: str
    personName: Optional[str] = None
    personInitials: Optional[str] = None
    setAt: datetime


class TaskResponse(BaseModel):
    """Task response schema."""
    id: UUID
    userId: UUID
    title: str
    description: Optional[str] = None
    priority: int = Field(..., ge=0, le=100)
    status: TaskStatus
    estimatedMinutes: Optional[int] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None
    completedAt: Optional[datetime] = None
    createdAt: datetime
    updatedAt: datetime
    source: Optional[TaskSource] = None
    sourceRef: Optional[str] = None
    sourceId: Optional[str] = None
    notes: Optional[str] = None
    contextReasoning: Optional[str] = None
    dealId: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    link: Optional[str] = None
    linkLabel: Optional[str] = None
    category: Optional[str] = None
    position: int
    # Manual agenda ordering (replaces AI scoring). NULL = unordered ("to order" queue).
    agendaOrder: Optional[int] = None
    subtasks: List[SubTaskResponse] = []
    # Hierarchy
    parentId: Optional[UUID] = None
    childPosition: int = 0
    # Source email enrichment (joined from EmailProcessed by sourceId)
    sourceThreadId: Optional[str] = None
    sourceSender: Optional[str] = None
    sourceSubject: Optional[str] = None
    # Awaiting / pending metadata (stored in Task.flags JSONB)
    pendingSince: Optional[datetime] = None
    blocker: Optional[BlockerInfo] = None
    awaitingParty: Optional[str] = None
    # Waiting-on merge compatibility bucket (pending tasks only). Same non-null value =
    # mergeable together via POST /merge-waiting-on; null = not mergeable. Drives the
    # Awaiting view's grey-out so an invalid merge can't be selected.
    mergeKey: Optional[str] = None
    # Composition (pending tasks only) — when the linked commitment is composed/merged,
    # atomicRecord holds the constituent sub-actions so the Awaiting view + detail panel can
    # render "one waiting-on covering N sub-actions" instead of N separate cards.
    compositionOrigin: Optional[str] = None
    atomicRecord: Optional[List[Dict[str, Any]]] = None
    # Follow-up state hydrated from the linked commitment (pending tasks only)
    followUpsSent: Optional[int] = None
    followUpDraftReady: Optional[bool] = None
    # Soft "estimated" due date for a waiting-on with no explicit deadline — the cadence
    # default (createdAt + type cadence business days). Display/sort only; never marks late.
    inferredDueDate: Optional[datetime] = None
    # Linked commitment id — lets the awaiting UI address the backing commitment
    # (e.g. merge-waiting-on takes commitment ids, not task ids).
    commitmentId: Optional[UUID] = None

    class Config:
        from_attributes = True


class CreateTaskRequest(BaseModel):
    """Create task request."""
    title: str
    description: Optional[str] = None
    priority: Optional[int] = Field(50, ge=0, le=100)
    status: Optional[TaskStatus] = TaskStatus.not_categorized
    estimatedMinutes: Optional[int] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None
    source: Optional[TaskSource] = None
    sourceRef: Optional[str] = None
    sourceId: Optional[str] = None
    notes: Optional[str] = None
    dealId: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    link: Optional[str] = None
    linkLabel: Optional[str] = None
    category: Optional[str] = None
    subtasks: Optional[List[CreateSubTaskRequest]] = None
    parentId: Optional[UUID] = None


class UpdateTaskRequest(BaseModel):
    """Update task request."""
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = Field(None, ge=0, le=100)
    status: Optional[TaskStatus] = None
    estimatedMinutes: Optional[int] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None
    notes: Optional[str] = None
    contextReasoning: Optional[str] = None
    dealId: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    link: Optional[str] = None
    linkLabel: Optional[str] = None
    category: Optional[str] = None
    parentId: Optional[UUID] = None
    childPosition: Optional[int] = None
    # Awaiting / pending metadata (persisted via Task.flags JSONB)
    pendingSince: Optional[datetime] = None
    blocker: Optional[BlockerInfo] = None
    awaitingParty: Optional[str] = None


class NestTaskRequest(BaseModel):
    """Nest or un-nest a task."""
    parentId: Optional[UUID] = None  # null = promote to root
    childPosition: int = 0


# Awaiting detail (paused-task sidebar) schemas
class AwaitingHistoryEvent(BaseModel):
    """One line in the awaiting sidebar's PROJECT HISTORY timeline."""
    date: str  # ISO timestamp
    text: str
    actor: Optional[str] = None  # "you" | "them" | None (system) — rollout 06 Activity dot


class AwaitingFollowUp(BaseModel):
    """A follow-up email (sent or drafted) tied to the task's commitment."""
    date: str  # ISO timestamp (sentAt for sent, generatedAt for drafted)
    status: str  # "sent" | "drafted"
    subject: Optional[str] = None
    body: Optional[str] = None


class AwaitingDetailResponse(BaseModel):
    """Composite payload for the awaiting (paused) task detail sidebar."""
    taskId: UUID
    history: List[AwaitingHistoryEvent] = []
    followUps: List[AwaitingFollowUp] = []
    escalations: List[Dict[str, Any]] = []  # reserved — always [] until escalation ships
    followUpsSent: int = 0
    followUpDraftReady: bool = False
    # Set when the user snoozed the follow-up and it hasn't woken yet — drives the
    # "Snoozed until X · Unsnooze" chip. None = not snoozed.
    followUpSnoozedUntil: Optional[datetime] = None


class ReorderTasksRequest(BaseModel):
    """Reorder tasks request."""
    taskIds: List[str]
    status: Optional[TaskStatus] = None
    parentId: Optional[UUID] = None  # reorder children of this parent


class ReorderAgendaRequest(BaseModel):
    """Full-list agenda reorder — sets agendaOrder = index+1 for each id in order."""
    orderedTaskIds: List[str]


class AgendaPositionRequest(BaseModel):
    """Insert a single task at 1-based agenda position K (shifts others >= K)."""
    position: int = Field(..., ge=1)


class AgendaItemResponse(BaseModel):
    """Lean ordered-agenda row for the overlay reorder wheel."""
    id: UUID
    title: str
    agendaOrder: int
    dealName: Optional[str] = None


# AI Suggestion schemas
class AISuggestionResponse(BaseModel):
    """AI suggestion response schema."""
    id: UUID
    userId: UUID
    title: str
    description: Optional[str] = None
    suggestedPriority: int = Field(..., ge=0, le=100)
    estimatedMinutes: int
    source: TaskSource
    sourceRef: str
    sourceId: Optional[str] = None
    suggestedStatus: TaskStatus
    suggestedDueDate: Optional[datetime] = None
    createdAt: datetime
    isQuickTask: bool
    dismissedAt: Optional[datetime] = None
    acceptedAt: Optional[datetime] = None
    expiredAt: Optional[datetime] = None
    expiryReason: Optional[str] = None
    dealId: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    # Priority system (P0-P4)
    priorityLevel: Optional[PriorityLevel] = None
    urgencyScore: Optional[int] = None
    importanceScore: Optional[int] = None
    priorityExplanation: Optional[str] = None
    extractedSignals: Optional[List[ExtractedSignal]] = None
    # Source email enrichment (joined from EmailProcessed by sourceId)
    sourceThreadId: Optional[str] = None
    sourceSender: Optional[str] = None
    sourceSubject: Optional[str] = None

    class Config:
        from_attributes = True


class AcceptSuggestionRequest(BaseModel):
    """Accept suggestion request."""
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = Field(None, ge=0, le=100)
    status: Optional[TaskStatus] = None
    estimatedMinutes: Optional[int] = None
    dueDate: Optional[datetime] = None
    notes: Optional[str] = None


class DismissSuggestionRequest(BaseModel):
    """Optional payload when dismissing a suggestion. All fields optional —
    a body-less POST or {} still works as a silent dismiss."""
    reasonCategory: Optional[str] = None
    reasonText: Optional[str] = Field(None, max_length=500)


class FalseNegativeRequest(BaseModel):
    """Report a missed commitment on an email or meeting. Exactly one of
    gmailMessageId / emailProcessedId / meetingProcessedId must be set."""
    gmailMessageId: Optional[str] = None
    emailProcessedId: Optional[UUID] = None
    meetingProcessedId: Optional[UUID] = None
    reasonCategory: str = Field(..., min_length=1)
    reasonText: str = Field(..., min_length=1, max_length=500)
    # Which flow the miss belongs to. Defaults to user-commitment so existing callers
    # are unaffected; the WOO "missed one" reporter passes "counterparty_v1".
    pipeline: str = Field("commitment_v1", min_length=1, max_length=40)


class FalseNegativeCandidateResponse(BaseModel):
    """An email that Togi processed but extracted zero action items — candidate for false-neg report."""
    id: UUID
    emailId: str
    threadId: Optional[str] = None
    subject: str
    from_: str = Field(..., alias="from")
    processedAt: datetime
    isRead: bool

    class Config:
        from_attributes = True
        populate_by_name = True


class SuggestionFeedbackResponse(BaseModel):
    """Response after creating a feedback row."""
    id: UUID
    feedbackType: FeedbackType
    createdAt: datetime

    class Config:
        from_attributes = True
