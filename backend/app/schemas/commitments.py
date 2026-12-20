"""Commitment architecture schemas (Spec 2.x surfaces)."""


from datetime import datetime
from email.utils import parseaddr
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models import (
    AccountType,
    CommitmentDirection,
    CommitmentEventType,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    ContextType,
    PriorityLevel,
    SignalSourceType,
    TaskStatus,
)

from .api import (
    TaskResponse,
)

# ============================================================================
# Commitment Architecture Schemas
# ============================================================================

# --- Account ---

class AccountResponse(BaseModel):
    id: UUID
    userId: UUID
    name: str
    accountType: AccountType
    systemRefs: Optional[Dict[str, Any]] = None
    stakeholderMap: Optional[List[Dict[str, Any]]] = None
    communicationBaseline: Optional[Dict[str, Any]] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CreateAccountRequest(BaseModel):
    name: str
    accountType: Optional[AccountType] = AccountType.customer
    systemRefs: Optional[Dict[str, Any]] = None


class UpdateAccountRequest(BaseModel):
    name: Optional[str] = None
    accountType: Optional[AccountType] = None
    systemRefs: Optional[Dict[str, Any]] = None
    stakeholderMap: Optional[List[Dict[str, Any]]] = None
    communicationBaseline: Optional[Dict[str, Any]] = None


# --- Context ---

class ContextResponse(BaseModel):
    id: UUID
    userId: UUID
    type: ContextType
    name: str
    accountId: Optional[UUID] = None
    accountIds: Optional[List[str]] = None
    parentContextId: Optional[UUID] = None
    stage: Optional[str] = None
    healthScore: int = 50
    dueDate: Optional[datetime] = None   # rollout 06 — project deadline ("proj. Sep 24")
    legacyDealContextId: Optional[UUID] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CreateContextRequest(BaseModel):
    type: ContextType
    name: str
    accountId: Optional[UUID] = None
    parentContextId: Optional[UUID] = None
    stage: Optional[str] = None


class UpdateContextRequest(BaseModel):
    name: Optional[str] = None
    stage: Optional[str] = None
    healthScore: Optional[int] = Field(None, ge=0, le=100)
    dueDate: Optional[datetime] = None   # rollout 06 — explicit null clears it


# --- Commitment ---

class CommitmentConfidence(BaseModel):
    action: str = "medium"  # high/medium/low
    actor: str = "medium"
    temporal: str = "medium"
    composite: str = "medium"


class CommitmentResponse(BaseModel):
    id: UUID
    userId: UUID
    primaryContextId: Optional[UUID] = None
    secondaryContextIds: Optional[List[str]] = None
    type: CommitmentType
    direction: CommitmentDirection
    explicitOrImplicit: Optional[CommitmentExplicitness] = None
    owner: Optional[str] = None
    recipient: Optional[str] = None
    description: str
    sourceText: Optional[str] = None
    flags: Optional[List[str]] = None
    confidence: Optional[CommitmentConfidence] = None
    status: CommitmentStatus
    deadlines: Optional[Dict[str, Any]] = None
    dependencies: Optional[List[Dict[str, Any]]] = None
    # Source
    sourceType: Optional[SignalSourceType] = None
    sourceId: Optional[str] = None
    # Snooze
    snoozedUntil: Optional[datetime] = None
    # v2.2 Composition Layer
    outputClass: Optional[str] = None
    compositionOrigin: Optional[str] = None
    atomicRecord: Optional[List[Dict[str, Any]]] = None
    compositionMetadata: Optional[Dict[str, Any]] = None
    counterpartyName: Optional[str] = None
    counterpartyEmailOrDomain: Optional[str] = None
    counterpartyKind: Optional[str] = None
    # Completion Detection (V1) — populated when status == completed
    completedAt: Optional[datetime] = None
    closureChannel: Optional[str] = None
    closureConfidence: Optional[float] = None
    closureArtifactId: Optional[str] = None
    closureDetectionAt: Optional[datetime] = None
    closureVerificationAt: Optional[datetime] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CompleteCommitmentRequest(BaseModel):
    """Optional payload when completing a commitment via /complete.

    For manual user clicks, no body is needed (channel defaults to "manual").
    Used by the sidebar confirm-prompt accept path to attribute the closure
    to its triggering Ch2/Ch3 detection."""
    channel: Optional[str] = None  # ClosureChannel value
    confidence: Optional[float] = Field(None, ge=0, le=1)
    artifactId: Optional[str] = None  # Gmail messageId
    coverage: Optional[str] = None  # full | partial | none — from classifier
    closureReason: Optional[str] = None  # completed_by_other (third-party prompt confirmed)
    # "Already done — Togi missed this" flow: the user picked the email that
    # completed it (artifactId). Files a completion_v1 false_negative dev ticket
    # linked to the commitment. A plain manual Done never sets this.
    reportMissed: bool = False


class CommitmentCompletionResponse(BaseModel):
    """Returned by /complete and /reopen. Includes the undo window deadline
    so the client can render an Undo affordance with a known expiry."""
    commitment: CommitmentResponse
    undoUntil: Optional[datetime] = None


class CompletionPromptResponse(BaseModel):
    """Shape returned by GET /api/gmail/completion-prompts for the sidebar.

    Represents one pending confirm-prompt: a medium-confidence classifier hit
    that needs user confirmation. The sidebar renders one card per response."""
    eventId: UUID
    commitmentId: UUID
    commitmentTitle: str
    commitmentDescription: str
    channel: str  # outbound_match | inbound_implicit
    confidence: float
    coverage: Optional[str] = None  # full | partial | none
    reasoning: Optional[str] = None
    artifactId: Optional[str] = None  # Gmail messageId that triggered detection
    threadId: Optional[str] = None
    createdAt: datetime
    firstViewedAt: Optional[datetime] = None
    # Provenance — "where this came from", so a confirm-prompt is verifiable, not alien.
    commitmentSourceThreadId: Optional[str] = None  # thread the commitment was detected in
    commitmentSourceSubject: Optional[str] = None   # subject of that source email
    commitmentCreatedAt: Optional[datetime] = None  # when Togi detected the commitment
    isParentAccepted: bool = False                  # user accepted it (has a Task) vs suggested
    # Third-party completion (someone else in the thread delivered): who, and the reason the
    # confirm records on the close.
    senderRole: Optional[str] = None                # counterparty | third_party
    completedBy: Optional[str] = None               # the third party's address
    closureReason: Optional[str] = None             # completed_by_other


class CreateCommitmentRequest(BaseModel):
    description: str
    type: Optional[CommitmentType] = CommitmentType.standard
    direction: Optional[CommitmentDirection] = CommitmentDirection.made
    primaryContextId: Optional[UUID] = None
    owner: Optional[str] = None
    recipient: Optional[str] = None
    deadlines: Optional[Dict[str, Any]] = None


class UpdateCommitmentRequest(BaseModel):
    status: Optional[CommitmentStatus] = None
    title: Optional[str] = Field(None, max_length=200)
    description: Optional[str] = None
    deadlines: Optional[Dict[str, Any]] = None
    dueDate: Optional[datetime] = None          # convenience — mapped to deadlines.explicit_deadline
    reminderDate: Optional[datetime] = None
    notes: Optional[str] = None
    link: Optional[str] = Field(None, max_length=2048)
    primaryContextId: Optional[UUID] = None
    estimatedMinutes: Optional[int] = Field(None, ge=0)  # Drives isQuickTask (<=3); ⚡ toggle
    area: Optional[str] = Field(None, max_length=80)     # rollout 06 — Area tile; written through to Task.category


class CreateWaitingOnRequest(BaseModel):
    """Manual "wait on them?" payload from the extension after a user commitment
    completes. Creates a pending Task (with blocker) that surfaces in the web
    Awaiting view. `title` is the action; `counterpartyName` is who we're waiting on."""
    title: str
    counterpartyName: Optional[str] = None
    counterpartyEmail: Optional[str] = None
    dueDate: Optional[datetime] = None


class CreateCommitmentFromEmailRequest(BaseModel):
    """Manual "add commitment" from the Gmail extension. Creates a thread-linked,
    counterparty-aware user_commitment that is immediately accepted (status=pending +
    a linked Task) so it surfaces in the sidebar as an accepted commitment AND is
    tracked by completion/counterparty detection, exactly like a detected one.
    Counterparty is pre-filled from the email's sender on the client and editable;
    `status` is the target column for the linked Task."""
    gmailMessageId: str
    threadId: Optional[str] = None
    title: str
    description: Optional[str] = None
    priority: Optional[int] = Field(None, ge=0, le=100)
    status: Optional[TaskStatus] = None
    estimatedMinutes: Optional[int] = None
    counterpartyName: Optional[str] = None
    counterpartyEmailOrDomain: Optional[str] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None
    # Parity with the dashboard "Add task" field set — persisted on the commitment
    # (notes/link) and its linked Task (notes/link/linkLabel/category=area).
    notes: Optional[str] = None
    link: Optional[str] = None
    linkLabel: Optional[str] = None
    area: Optional[str] = None


class AcceptCommitmentRequest(BaseModel):
    """Optional overrides when accepting a commitment into a Task.
    Field shape mirrors AcceptSuggestionRequest for client parity."""
    title: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = Field(None, ge=0, le=100)
    status: Optional[TaskStatus] = None
    estimatedMinutes: Optional[int] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None
    notes: Optional[str] = None
    # When set, accept the commitment INTO the agenda at this 1-based position
    # (shifts existing tasks >= K down by 1). Omitted → task is left unordered
    # (goes to the dashboard "to order" queue). Set by the overlay reorder wheel.
    agendaOrder: Optional[int] = Field(None, ge=1)


class DismissCommitmentRequest(BaseModel):
    """Optional reason payload when dismissing a commitment."""
    reasonCategory: Optional[str] = None
    reasonText: Optional[str] = None
    # Wrong waiting-on: the user's corrected project / project owner. Recorded as
    # before→after on the feedback ticket (editDiff) AND written back to the
    # context's Gate C ownership cache as a sticky user override.
    correctedProject: Optional[str] = None
    correctedOwner: Optional[str] = None


class PersonRef(BaseModel):
    """Who-strip person (rollout 06): the card's holder (does it) / owner (accountable)."""
    name: Optional[str] = None
    email: Optional[str] = None
    isMe: bool = False


class SubtaskRef(BaseModel):
    """A child Task of the card's linked Task (rollout 06 "Subtasks (n)" row)."""
    id: UUID
    title: str
    completed: bool = False


class CommitmentDisplayResponse(BaseModel):
    """UI-shaped commitment response. All UI-derived fields (priorityLevel,
    suggestedPriority, suggestedDueDate, etc.) are computed server-side via
    services/intelligence/commitment_response.py."""
    id: UUID
    # Identity / classification
    title: str
    description: str
    type: CommitmentType
    direction: CommitmentDirection
    explicitOrImplicit: Optional[CommitmentExplicitness] = None
    flags: List[str] = Field(default_factory=list)
    confidence: Optional[Dict[str, Any]] = None
    # Source
    sourceType: Optional[str] = None  # 'email' | 'meeting' string for UI
    sourceId: Optional[str] = None
    sourceRef: Optional[str] = None
    sourceThreadId: Optional[str] = None
    sourceSender: Optional[str] = None
    sourceText: Optional[str] = None            # triggering excerpt — drives the brain-icon "why"
    detectionReasoning: Optional[str] = None    # generated one-line "why" shown as the card rationale (v2.8: all passes)
    # Effort / scheduling
    estimatedMinutes: int = 15
    suggestedDueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None      # inline-editable; in-app reminder
    notes: Optional[str] = None                  # inline-editable
    link: Optional[str] = None                   # inline-editable
    # Priority (constant since scoring removal — kept: frontends require these)
    suggestedPriority: int = 50
    priorityLevel: PriorityLevel = PriorityLevel.P2
    suggestedStatus: TaskStatus = TaskStatus.pending
    priorityExplanation: str = ""
    # Convenience
    isQuickTask: bool = False
    # Lifecycle
    status: CommitmentStatus
    acceptedAt: Optional[datetime] = None
    dismissedAt: Optional[datetime] = None
    createdAt: datetime
    # Deal context (denormalized)
    dealId: Optional[str] = None
    primaryContextId: Optional[UUID] = None
    # Project ownership (card ⓘ icon): context name + the cached Gate C tag for this
    # commitment's counterparty (or the Gate A whole-context verdict). All None =
    # never assessed. Read from cache only — never triggers detection.
    contextName: Optional[str] = None
    # The project / initiative name the UI shows (`commitment_response.initiative_label`): the
    # architecture Initiative, else projectLabel, else contextName — never a person placeholder.
    initiativeId: Optional[UUID] = None
    initiativeName: Optional[str] = None
    projectLabel: Optional[str] = None
    projectOwner: Optional[str] = None
    userIsOwner: Optional[bool] = None
    ownershipReasoning: Optional[str] = None
    # v2.2 Composition Layer — surfaced so UI can render Split / Merge actions.
    outputClass: Optional[str] = None
    compositionOrigin: Optional[str] = None
    atomicRecord: Optional[List[Dict[str, Any]]] = None
    counterpartyName: Optional[str] = None
    counterpartyEmailOrDomain: Optional[str] = None
    # Deal context (joined from DealContext by dealId) — surfaced for the extension card
    dealName: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    # Completion detection (set when status → completed via any channel)
    completedAt: Optional[datetime] = None
    closureChannel: Optional[str] = None
    closureConfidence: Optional[float] = None
    # Gmail messageId of the email that completed this (Ch2/3; null for manual).
    closureArtifactId: Optional[str] = None
    # Thread of that completing email, derived from EmailProcessed at read time so
    # the sidebar can jump to it even when it lives in a different thread.
    closureThreadId: Optional[str] = None
    # Linked Task id (set once accepted) — enables deep-linking from the extension to the web app
    taskId: Optional[UUID] = None
    # Linked Task's 1-based manual agenda rank (overlay card #); None → "N/A"
    agendaOrder: Optional[int] = None
    # Rollout 06 (ENABLE_UI_V14) — all None while the flag is off.
    holder: Optional[PersonRef] = None
    owner: Optional[PersonRef] = None
    # UI v4: every person a waiting-on item waits on (primary first); [] on your own rows.
    holders: List[PersonRef] = []
    # UI v4: who is waiting on this commitment of yours (user-set; you when unset). None on WOO rows.
    owedTo: Optional[PersonRef] = None
    area: Optional[str] = None
    projectDueDate: Optional[datetime] = None
    nextFollowUpAt: Optional[datetime] = None
    closureReason: Optional[str] = None
    subtaskCount: Optional[int] = None
    subtasks: Optional[List[SubtaskRef]] = None
    # Processed messages in the source thread (approximate; never a live Gmail call).
    sourceThreadMessageCount: Optional[int] = None

    class Config:
        from_attributes = True


class AcceptCommitmentResponse(BaseModel):
    """Returned by POST /api/commitments/{id}/accept."""
    task: TaskResponse
    commitment: CommitmentDisplayResponse


class PersonInput(BaseModel):
    """A person picked in the who-strip (rollout 06): name and/or email."""
    name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(None, max_length=320)

    @field_validator("email")
    @classmethod
    def _one_plain_address(cls, v: Optional[str]) -> Optional[str]:
        """One address (a bare domain is allowed: the counterparty may only be known by domain).
        A display-name form ('"Paul" <paul@x.example>') is reduced to its address, because the
        panel resends the stored primary as-is on every extras edit; a list or header-breaking
        characters are rejected. These values end up in the Cc header of the follow-up draft."""
        if v is None:
            return None
        v = v.strip()
        if not v:
            return None
        if any(ch in v for ch in ",;\r\n"):
            raise ValueError("one plain email address")
        if "@" in v:
            v = parseaddr(v)[1]
            if "@" not in v:
                raise ValueError("one plain email address")
        if any(ch in v for ch in '<>"\t '):
            raise ValueError("one plain email address")
        return v


class PeopleRequest(BaseModel):
    """PATCH /api/commitments/{id}/people — hand off / back to me / owner change."""
    holder: Optional[PersonInput] = None
    owner: Optional[PersonInput] = None
    owedTo: Optional[PersonInput] = None  # UI v4 — your own commitments only
    # UI v4 multi-holder: the full list; [0] is the primary (hand-off / take-back rules apply), the rest are extraHolders.
    holders: Optional[List[PersonInput]] = Field(None, max_length=20)


class PeopleResponse(BaseModel):
    commitment: CommitmentDisplayResponse
    task: Optional[TaskResponse] = None
    # Neither holder nor owner is the user → the card was hidden (ownership gate).
    hidden: bool = False


class FieldChangeRequest(BaseModel):
    """POST /api/feedback/field-change (rollout 06): one generic edit-feedback write
    for a change the card made client-side — {commitmentId, field, before, after, emailId?}."""
    commitmentId: UUID
    field: str = Field(..., max_length=40)
    before: Optional[Any] = None
    after: Optional[Any] = None
    emailId: Optional[str] = None

    @field_validator("before", "after")
    @classmethod
    def _scalar_only(cls, v: Any) -> Any:
        # Lands in JSONB unbounded otherwise: scalars only, short strings.
        if v is None or isinstance(v, (bool, int, float)):
            return v
        if isinstance(v, str):
            if len(v) > 200:
                raise ValueError("value too long (max 200 characters)")
            return v
        raise ValueError("before/after must be a scalar")


class ReplyFollowupResponse(BaseModel):
    """Returned by GET /api/gmail/reply-followup — drives the extension's persistent
    post-reply results tray. After a user replies in a thread, this surfaces:
      - confirmPrompts: pending Ch2/Ch3 medium-confidence confirm prompts,
      - autoCompleted: user commitments closed via an email channel since the reply
        (high-confidence auto-close — there's no prompt for these),
      - counterparty: counterparty commitments to wait on, detected in the thread.
    Thread-scoped so it works after the user navigates away from the replied email.

    `processed` flips true once the reply has been scanned by the sent-email pass, so
    the extension can show a terminal "nothing to confirm" state instead of spinning
    forever when the reply produced no completion/counterparty."""
    processed: bool = False
    confirmPrompts: List[CompletionPromptResponse] = Field(default_factory=list)
    autoCompleted: List[CommitmentDisplayResponse] = Field(default_factory=list)
    counterparty: List[CommitmentDisplayResponse] = Field(default_factory=list)


class PendingThread(BaseModel):
    """One thread with outstanding actions for the extension's 'needs attention' feed."""
    threadId: str
    subject: Optional[str] = None  # email subject (from a commitment's sourceRef) for the card header
    completionPrompts: List[CompletionPromptResponse] = Field(default_factory=list)
    openWOOs: List[CommitmentDisplayResponse] = Field(default_factory=list)
    autoCompleted: List[CommitmentDisplayResponse] = Field(default_factory=list)
    reminders: List[CommitmentDisplayResponse] = Field(default_factory=list)


class PendingActionsResponse(BaseModel):
    """Returned by GET /api/gmail/pending-actions — user-wide list of threads Togi is
    waiting on the USER to act on (confirm a completion, or accept/decline a waiting-on),
    grouped by thread. Powers the bottom 'needs your attention' feed; reconstructable
    after a reload since the server is the source of truth."""
    threads: List[PendingThread] = Field(default_factory=list)


class ManualWaitingOnRequest(BaseModel):
    """Manual 'waiting on others' add from the extension's WOO section (context · who ·
    what). Creates an accepted counterparty_commitment + a linked Awaiting task, so it
    appears in BOTH the § WOO list and the web Awaiting view."""
    title: str                                   # what you're waiting on
    counterpartyName: Optional[str] = None       # who
    counterpartyEmail: Optional[str] = None
    dealId: Optional[str] = None                 # context
    threadId: Optional[str] = None
    messageId: Optional[str] = None
    dueDate: Optional[datetime] = None
    reminderDate: Optional[datetime] = None


# --- Commitment Event Log ---

class CommitmentEventLogResponse(BaseModel):
    id: UUID
    commitmentId: Optional[UUID] = None
    contextId: Optional[UUID] = None
    userId: UUID
    eventType: CommitmentEventType
    actor: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
    createdAt: datetime

    class Config:
        from_attributes = True


# --- Person Entity ---

class PersonEntityResponse(BaseModel):
    id: UUID
    userId: UUID
    canonicalEmail: str
    displayName: Optional[str] = None
    identities: Optional[Dict[str, Any]] = None
    accountId: Optional[UUID] = None
    roleClassification: Optional[str] = None
    communicationBaseline: Optional[Dict[str, Any]] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


# --- User Responsibility Profile ---

class UserResponsibilityProfileResponse(BaseModel):
    id: UUID
    userId: UUID
    roleDescription: Optional[str] = None
    coreAreas: Optional[List[str]] = None
    quarterlyPriorities: Optional[List[str]] = None
    reportingStructure: Optional[Dict[str, Any]] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class UpdateUserResponsibilityProfileRequest(BaseModel):
    roleDescription: Optional[str] = None
    coreAreas: Optional[List[str]] = Field(None, min_length=3, max_length=7)
    quarterlyPriorities: Optional[List[str]] = Field(None, min_length=2, max_length=4)
    reportingStructure: Optional[Dict[str, Any]] = None


# --- User Identity (v2.2 Detection Fixes — Gate 2 anchor) ---

def _validate_domain(value: str) -> str:
    """Strip a leading @ and lowercase; reject obviously bad domains."""
    cleaned = value.strip().lower().lstrip("@")
    if not cleaned or "@" in cleaned or " " in cleaned or "." not in cleaned:
        raise ValueError(f"invalid domain: {value!r}")
    return cleaned


class UserIdentityResponse(BaseModel):
    """The five User Identity fields surfaced to clients."""
    displayName: Optional[str] = None
    nameVariations: List[str] = Field(default_factory=list)
    emailAliases: List[str] = Field(default_factory=list)
    organizationDomains: List[str] = Field(default_factory=list)
    primaryEmail: EmailStr
    sentBackfillStatus: Optional[str] = None  # pending | running | complete | failed

    class Config:
        from_attributes = True


class UserIdentityUpdate(BaseModel):
    """PUT /profile/identity body. Each field is independently optional so the
    UI can patch one tag-input at a time without resending the whole object."""
    displayName: Optional[str] = Field(None, max_length=200)
    nameVariations: Optional[List[str]] = Field(None, max_length=10)
    emailAliases: Optional[List[EmailStr]] = Field(None, max_length=10)
    organizationDomains: Optional[List[str]] = Field(None, max_length=20)

    def normalized_organization_domains(self) -> Optional[List[str]]:
        if self.organizationDomains is None:
            return None
        return [_validate_domain(d) for d in self.organizationDomains]
