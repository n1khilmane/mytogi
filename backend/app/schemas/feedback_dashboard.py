"""Feedback dashboard (admin all-users view) + replay schemas."""


from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field

from app.models import (
    CommitmentType,
    FailureStage,
    FeedbackType,
)

# ============================================================================
# Feedback Dashboard (all-users admin view)
# ============================================================================

class FeedbackDashboardEmail(BaseModel):
    id: UUID
    emailId: str
    threadId: Optional[str] = None
    subject: str
    from_: str = Field(..., alias="from")

    class Config:
        populate_by_name = True


class FeedbackDashboardMeeting(BaseModel):
    id: UUID
    meetingId: str
    meetingName: str


class FeedbackDashboardRow(BaseModel):
    id: UUID
    ticketNumber: int = 0  # shown as FB-<n>
    userId: UUID
    userEmail: str
    userName: Optional[str] = None
    feedbackType: FeedbackType
    pipeline: Optional[str] = None
    reasonCategory: Optional[str] = None
    reasonText: Optional[str] = None
    editDiff: Optional[Dict[str, Dict[str, Any]]] = None
    originalSuggestion: Optional[Dict[str, Any]] = None
    commitmentType: Optional[CommitmentType] = None
    flags: Optional[List[str]] = None
    failureStage: Optional[FailureStage] = None
    devStatus: str = "new"
    devStatusAt: Optional[datetime] = None
    devStatusBy: Optional[str] = None
    devTargetDate: Optional[date] = None  # when we expect it fixed (optional)
    devStartDate: Optional[date] = None  # first move to in_progress
    completedAt: Optional[datetime] = None
    resolutionNote: Optional[str] = None  # what was done (done) / why (archived)
    verifyStep: Optional[str] = None  # internal | founders | beta | everyone
    reviewOn: Optional[date] = None  # Long Term: when to look at it again
    reviewTrigger: Optional[str] = None  # Long Term: "bring back when"
    reviewAfterId: Optional[UUID] = None  # Long Term: resurfaces when this ticket closes
    dueForReview: bool = False  # Long Term and the review date / blocking ticket has come
    # Ticket fields (docs/specs/feedback-tracker/spec.md). title is derived for system rows.
    title: str = ""
    body: Optional[str] = None
    ticketType: str = "dismissed"  # dismissed | missed | edited | ui | backend
    intakeChannel: Optional[str] = None
    priority: str = "med"
    area: Optional[str] = None  # ui | backend | detection; NULL = untagged
    assigneeId: Optional[UUID] = None
    assigneeName: Optional[str] = None
    userFlagged: Optional[bool] = None
    groupId: Optional[UUID] = None  # set on a case: the ticket it was grouped into
    caseCount: int = 1  # tickets: this row + its grouped cases
    commentCount: int = 0
    attachmentCount: int = 0
    # Deadline: New -> end of its 2-working-day limit; in_progress / discuss / verifying
    # -> end of devTargetDate if set. slaState ok | due_soon | overdue; else both None.
    slaDueAt: Optional[datetime] = None
    slaState: Optional[str] = None
    createdAt: datetime
    suggestionId: Optional[UUID] = None
    emailProcessedId: Optional[UUID] = None
    email: Optional[FeedbackDashboardEmail] = None
    meetingProcessedId: Optional[UUID] = None
    meeting: Optional[FeedbackDashboardMeeting] = None
    # SEC-11: list views mask emails and drop bodies; GET /dashboard/{id} returns the full row.
    redacted: bool = False


class FeedbackDashboardPage(BaseModel):
    rows: List[FeedbackDashboardRow]
    total: int
    limit: int
    offset: int


class CountBucket(BaseModel):
    key: str
    count: int


class UserCountBucket(BaseModel):
    userId: UUID
    userEmail: str
    userName: Optional[str] = None
    count: int


class FeedbackDashboardStats(BaseModel):
    total: int
    byType: Dict[str, int]
    byFailureStage: Dict[str, int]
    byReasonCategory: Dict[str, int]
    byDevStatus: Dict[str, int] = {}
    # NOT windowed by since/until — rows due today / past their deadline (feedback_sla).
    slaDueSoon: int = 0
    slaOverdue: int = 0
    newOverLimit: int = 0  # tickets past the 2-working-day New limit (subset of slaOverdue)
    openTickets: int = 0  # tickets in new / in_progress / discuss / verifying
    unassignedOpen: int = 0
    dueForReview: int = 0  # Long Term tickets whose review date or blocking ticket has come
    byUser: List[UserCountBucket]
    range: Dict[str, Optional[datetime]]  # {"since": ..., "until": ...}


class SetDevStatusRequest(BaseModel):
    """PATCH /api/feedback/{id}/status body. devStatus: one of feedback_helpers.DEV_STATUSES.
    devTargetDate omitted = keep the stored one, explicit null = clear it (back to new
    always clears). resolutionNote is required to enter done / archived. verifyStep
    (verifying) defaults to internal."""
    devStatus: str = Field(..., min_length=1)
    devTargetDate: Optional[date] = None
    resolutionNote: Optional[str] = Field(None, max_length=4000)
    verifyStep: Optional[str] = None
    # long_term: reviewOn defaults to FEEDBACK_LONG_TERM_REVIEW_DAYS from today
    reviewOn: Optional[date] = None
    reviewTrigger: Optional[str] = Field(None, max_length=500)
    reviewAfterId: Optional[UUID] = None
    # One line on why an overdue ticket slipped (asked by the web app); goes to the activity log.
    overdueReason: Optional[str] = Field(None, max_length=500)


class FeedbackCase(BaseModel):
    """GET /api/feedback/{id}/cases: one correction grouped into a ticket (the ticket's
    own row comes first)."""
    id: UUID
    userEmail: Optional[str] = None
    userName: Optional[str] = None
    feedbackType: FeedbackType
    reasonCategory: Optional[str] = None
    reasonText: Optional[str] = None
    editDiff: Optional[Dict[str, Dict[str, Any]]] = None
    commitmentId: Optional[UUID] = None
    emailSubject: Optional[str] = None
    meetingName: Optional[str] = None
    createdAt: datetime


class CreateManualFeedbackRequest(BaseModel):
    """POST /api/feedback/manual: a ticket the team files by hand (New feedback form)."""
    title: str = Field(..., min_length=1, max_length=200)
    body: Optional[str] = Field(None, max_length=20000)
    ticketType: str  # ui | backend
    priority: str = "med"
    assigneeId: Optional[UUID] = None
    devTargetDate: Optional[date] = None


class CreateCommentRequest(BaseModel):
    body: str = Field(..., min_length=1, max_length=10000)


class FeedbackCommentOut(BaseModel):
    id: UUID
    authorId: Optional[UUID] = None
    authorName: Optional[str] = None
    body: str
    createdAt: datetime


class FeedbackAttachmentOut(BaseModel):
    id: UUID
    kind: str
    filename: str
    mimeType: str
    sizeBytes: int
    uploadedBy: Optional[UUID] = None
    createdAt: datetime


class FeedbackEventOut(BaseModel):
    id: UUID
    actor: Optional[str] = None
    kind: str
    fromValue: Optional[str] = None
    toValue: Optional[str] = None
    createdAt: datetime


class FlagEditRequest(BaseModel):
    """POST /api/feedback/flag-edit: the user tapped "Togi should have known this" on a
    commitment they edited. Flags the latest edit row for that commitment."""
    commitmentId: UUID


class MoveCaseRequest(BaseModel):
    """POST /api/feedback/{id}/move-case: targetTicketId = the ticket to join;
    null = split the case out into its own ticket."""
    targetTicketId: Optional[UUID] = None


class UpdateFeedbackRequest(BaseModel):
    """PATCH /api/feedback/{id}: ticket fields. Only keys present in the body change;
    explicit null clears. ticketType (ui | backend) applies to manual tickets only."""
    title: Optional[str] = Field(None, max_length=200)
    body: Optional[str] = Field(None, max_length=20000)
    priority: Optional[str] = None
    area: Optional[str] = None  # feedback_helpers.AREAS; explicit null clears
    assigneeId: Optional[UUID] = None
    devTargetDate: Optional[date] = None
    verifyStep: Optional[str] = None
    ticketType: Optional[str] = None
    reviewOn: Optional[date] = None
    reviewTrigger: Optional[str] = Field(None, max_length=500)
    reviewAfterId: Optional[UUID] = None
    overdueReason: Optional[str] = Field(None, max_length=500)  # activity log only


class FeedbackDashboardUser(BaseModel):
    id: UUID
    email: str
    name: Optional[str] = None
    feedbackCount: int


class FeedbackAccessResponse(BaseModel):
    """GET /api/feedback/access: may the caller open the team dashboard?"""
    isTeam: bool


class FeedbackTeamMember(BaseModel):
    """GET /api/feedback/team: one registered user on the team allowlist."""
    id: UUID
    email: str
    name: Optional[str] = None


# === Replay schemas (feedback dashboard A/B against alternate models) ===

class ReplayModelsResponse(BaseModel):
    """Whitelist of models the replay dropdown can use. Sourced from
    backend/app/services/ai/gemini.py:ALLOWED_REPLAY_MODELS."""
    models: List[str]


class ReplayRequest(BaseModel):
    """Re-run a feedback row's stored prompt against an alternate Gemini model."""
    model: str = Field(..., min_length=1)


class ReplayInvocation(BaseModel):
    """Slim view of a model_invocations row for the dashboard. The full prompt and
    response text are surfaced as separate top-level fields on ReplayResult so the
    UI can stash the heavy strings in collapsibles."""
    id: UUID
    callSite: str
    promptVersion: str
    modelName: Optional[str] = None
    latencyMs: Optional[int] = None
    promptTokens: Optional[int] = None
    responseTokens: Optional[int] = None
    runType: str
    success: bool
    errorMessage: Optional[str] = None
    createdAt: datetime

    class Config:
        from_attributes = True


class ReplayResult(BaseModel):
    """One replay outcome — the alternate-model invocation row plus the parsed output
    so the UI can render commitment cards or a priority-score widget without
    re-parsing the response text on the client."""
    invocation: ReplayInvocation
    promptText: Optional[str] = None
    responseText: Optional[str] = None
    # Shape varies by callSite:
    #   detect_commitments → {"commitments": [{type, direction, title, description, ...}, ...]}
    #   score_commitment   → {"penalty_score", "return_score", "composite_score", "final_score", ...}
    parsed: Dict[str, Any]


class OrgchartReplayResult(BaseModel):
    """Before/after comparison for /feedback/{id}/replay-orgchart. `before` is
    the production parent invocation that produced the misfire; `after` is the
    new invocation rendered with the v2.3 org-chart-augmented identity block.
    `stillEmitsUserCommitment` is the headline pass/fail signal."""
    before: ReplayResult
    after: ReplayResult
    stillEmitsUserCommitment: bool
    orgchartMemberCount: int


class ReplayListResponse(BaseModel):
    """All existing replays for a feedback row plus the production parent invocation.
    Loaded lazily when the detail panel opens. The frontend renders `parent` as the
    'Prompt sent to model' / 'Raw model response' collapsibles, and each entry in
    `replays` as an alternate-model commitment card."""
    parentInvocationId: Optional[UUID] = None
    callSite: Optional[str] = None
    parent: Optional[ReplayResult] = None
    replays: List[ReplayResult]


# Daily Recap schemas
class DailyRecapResponse(BaseModel):
    """Daily recap response schema."""
    id: UUID
    userId: UUID
    date: datetime
    tasksCompleted: int
    tasksCreated: int
    suggestionsAccepted: int
    suggestionsDismissed: int
    timeSpent: int
    createdAt: datetime

    class Config:
        from_attributes = True


# Generic responses
class SuccessResponse(BaseModel):
    """Generic success response.

    `context_check_prompt` is set by /api/commitments/{id}/dismiss when the
    dismissal leaves the parent context with zero current records (Spec A —
    Dismissal-prompted context check).
    """
    success: bool = True
    context_check_prompt: Optional[Dict[str, Any]] = None


class ErrorResponse(BaseModel):
    """Generic error response."""
    error: str


class GoogleAuthUrlResponse(BaseModel):
    """Google OAuth URL response."""
    url: str
