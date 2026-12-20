"""Commitment architecture: accounts, contexts, commitments, event log, drafts."""


import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base

from .enums import (
    AccountType,
    CommitmentDirection,
    CommitmentEventType,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    CompositionOrigin,
    ContextActiveState,
    ContextType,
    CounterpartyKind,
    OutputClass,
    RelevanceTier,
    SignalSourceType,
)


class Account(Base):
    """Top-level persistent container representing an organization."""
    __tablename__ = "accounts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    accountType = Column(SQLEnum(AccountType), nullable=False, default=AccountType.customer)
    systemRefs = Column(JSONB, nullable=True)  # {"hubspot_company_id": "...", "salesforce_id": "..."}
    stakeholderMap = Column(JSONB, nullable=True)  # Array of person entity refs with roles
    communicationBaseline = Column(JSONB, nullable=True)  # Response latency norms, engagement frequency
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="accounts")
    contexts = relationship("Context", back_populates="account", foreign_keys="[Context.accountId]")
    personEntities = relationship("PersonEntity", back_populates="account")

    __table_args__ = (
        Index("idx_account_user", "userId"),
    )


class Context(Base):
    """Container that commitments attach to (Deal, Project, or Program)."""
    __tablename__ = "contexts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    type = Column(SQLEnum(ContextType), nullable=False)
    name = Column(String, nullable=False)
    accountId = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    accountIds = Column(JSONB, nullable=True)  # Array of account IDs for multi-account contexts
    parentContextId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    stage = Column(String, nullable=True)
    healthScore = Column(Integer, nullable=False, default=50)
    # Rollout 06: the project's own deadline — the "proj. Sep 24" tag on waiting-on
    # cards. Only a manual edit (dashboard) sets it; detection never does.
    dueDate = Column(DateTime(timezone=True), nullable=True)

    # Spec A — Context Active Determination state machine
    activeState = Column(String(20), nullable=False, server_default=ContextActiveState.active.value)
    activeStateChangedAt = Column(DateTime(timezone=True), nullable=True)
    activeStateConfidence = Column(Float, nullable=True)
    # No-Detection State: context active but no record above low-confidence threshold
    isNoDetection = Column(Boolean, nullable=False, server_default="false")
    # Soft-linked predecessor (closed > 90d ago → new context references prior)
    softLinkedFromId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    lastEvaluatedAt = Column(DateTime(timezone=True), nullable=True)
    # True when context was auto-created from a counterparty commitment that had
    # no existing context (no HubSpot deal linkage). UI surfaces an "auto-created,
    # rename?" affordance so users can curate.
    autoCreated = Column(Boolean, nullable=False, server_default="false")

    # WOO Responsibility Gate (Gate A) — cached "who is responsible for this context?"
    # decision so we don't re-call the LLM on every inbound email. Shape:
    #   {decision: "user"|"other"|"shared"|"unclear", confidence: float,
    #    reasoning: str, evaluatedAt: ISO8601, override: "user"|null}
    # `override` is set by the user's Restore action so a suppressed context is never
    # re-suppressed. NULL = not yet assessed. See services/detection/counterparty_evaluator.
    responsibilityAssessment = Column(JSONB, nullable=True)

    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="contexts")
    account = relationship("Account", back_populates="contexts", foreign_keys=[accountId])
    parentContext = relationship("Context", remote_side="Context.id", foreign_keys=[parentContextId])
    softLinkedFrom = relationship("Context", remote_side="Context.id", foreign_keys=[softLinkedFromId])
    commitments = relationship("Commitment", back_populates="primaryContext", foreign_keys="[Commitment.primaryContextId]")

    __table_args__ = (
        Index("idx_context_user", "userId"),
        Index("idx_context_type", "type"),
        Index("idx_context_parent", "parentContextId"),
        Index("idx_context_account", "accountId"),
        Index("idx_context_active_state", "userId", "activeState"),
        Index("idx_context_no_detection", "userId", "isNoDetection"),
    )


class Commitment(Base):
    """Atomic unit of work — a promise creating an expectation of action."""
    __tablename__ = "commitments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    primaryContextId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    secondaryContextIds = Column(JSONB, nullable=True)  # Array of context UUIDs

    # Classification
    type = Column(SQLEnum(CommitmentType, name="commitmenttype", create_type=False), nullable=False, default=CommitmentType.standard)
    direction = Column(SQLEnum(CommitmentDirection), nullable=False, default=CommitmentDirection.made)
    explicitOrImplicit = Column(SQLEnum(CommitmentExplicitness), nullable=True)

    # Content
    owner = Column(String, nullable=True)  # Email or name of responsible party
    recipient = Column(String, nullable=True)
    description = Column(Text, nullable=False)
    sourceText = Column(Text, nullable=True)  # Relevant excerpt from source
    # One-line LLM-generated rationale for "waiting on others" cards ("why the user is
    # waiting on this"). Populated only on counterparty commitments at detection time;
    # NULL on user commitments (their card derives "why" from sourceText/priorityExplanation).
    detectionReasoning = Column(Text, nullable=True)

    # Detection metadata
    flags = Column(JSONB, nullable=True)  # ["ownership_ambiguity", "low_specificity", ...]
    confidence = Column(JSONB, nullable=True)  # {action: "high", actor: "medium", temporal: "low", composite: "medium"}

    # Lifecycle
    status = Column(SQLEnum(CommitmentStatus), nullable=False, default=CommitmentStatus.detected)
    deadlines = Column(JSONB, nullable=True)  # {explicit_deadline: "2026-03-30", implied_deadline: "next week"}
    dependencies = Column(JSONB, nullable=True)  # [{commitment_id: "...", type: "blocks"}]

    # Source tracking
    sourceType = Column(SQLEnum(SignalSourceType), nullable=True)
    sourceId = Column(String, nullable=True)  # Gmail message ID, Calendar event ID

    # UI-parity fields (added for frontend cutover)
    title = Column(String(200), nullable=True)  # Short headline produced by LLM
    estimatedMinutes = Column(Integer, nullable=True)  # LLM-produced effort estimate
    sourceRef = Column(String, nullable=True)  # Email subject or meeting name
    sourceThreadId = Column(String, nullable=True)  # Gmail threadId for thread-preview UX
    sourceSender = Column(String, nullable=True)  # Cached "From" header
    dealId = Column(String, nullable=True)  # Denormalized HubSpot deal ID for Task creation parity
    # Inline-edit parity with Task — the overlay card edits these directly and they sync
    # to the linked Task on accept. Stored on the commitment so edits persist before a
    # Task exists (a detected suggestion can be edited and the changes carry over).
    notes = Column(Text, nullable=True)
    link = Column(String(2048), nullable=True)
    reminderDate = Column(DateTime(timezone=True), nullable=True)
    # Rollout 06: Area tile on the card. Lives here so a suggested card can carry one
    # before its Task exists; accept copies it to Task.category, PATCH writes through.
    area = Column(String(80), nullable=True)

    # Lifecycle timestamps (mirror AISuggestion pattern)
    acceptedAt = Column(DateTime(timezone=True), nullable=True)
    dismissedAt = Column(DateTime(timezone=True), nullable=True)
    expiredAt = Column(DateTime(timezone=True), nullable=True)
    expiryReason = Column(String(40), nullable=True)  # read_no_action | unread_aged | legacy_cutover | manual_redetect
    # Snooze: while > now() the commitment is excluded from the detected list
    snoozedUntil = Column(DateTime(timezone=True), nullable=True)

    # Completion Detection (V1) — set when status → completed via any channel
    completedAt = Column(DateTime(timezone=True), nullable=True)
    closureChannel = Column(String(20), nullable=True)  # manual | outbound_match | inbound_implicit | task_cascade
    closureConfidence = Column(Float, nullable=True)  # 0-1; null on manual
    closureArtifactId = Column(String, nullable=True)  # Gmail messageId that triggered close (Ch2/3)
    closureDetectionAt = Column(DateTime(timezone=True), nullable=True)
    closureVerificationAt = Column(DateTime(timezone=True), nullable=True)
    # Permanent blacklist of (artifactId, channel) pairs that must not re-trigger closure.
    # Appended on undo. Shape: [{"artifactId": "<gmail_msg_id>", "channel": "outbound_match"}, ...]
    closureSuppressed = Column(JSONB, nullable=True)

    # Counterparty Commitment Completion Detection (Spec 4)
    closureReason = Column(String(40), nullable=True)            # ClosureReason — why the dependency closed
    closureEngagementState = Column(String(20), nullable=True)   # ClosureEngagementState — pending|confirmed|undone|rejected
    # Next-closure forcing: after an undo, the next closure on this dep is forced to
    # low confidence; resets after a confirmed closure sticks one Undo Window.
    priorUndoCount = Column(Integer, nullable=False, server_default="0")

    # Follow-up Execution (Spec 5) — the follow-up cadence clock, independent of the
    # Spec 3 envisioned context_required_date (three-clocks model). `nextFollowUpAt` is
    # the "do not draft before" gate, set by the post-send 3/5/7 reset, snooze, or a
    # reject cooldown. First draft is gated on envisioned overdue (nextFollowUpAt null).
    priorFollowUpCount = Column(Integer, nullable=False, server_default="0")
    lastFollowUpSentAt = Column(DateTime(timezone=True), nullable=True)
    nextFollowUpAt = Column(DateTime(timezone=True), nullable=True)

    # v2.2 Composition Layer — routing class and composition state
    outputClass = Column(SQLEnum(OutputClass), nullable=False, server_default=OutputClass.user_commitment.value)
    compositionOrigin = Column(SQLEnum(CompositionOrigin), nullable=False, server_default=CompositionOrigin.single_atomic.value)
    # atomic_record: only set on composed/manual_merge rows. Array of per-atomic LLM output
    # used to recreate constituents on Split (spec §2.4). Required for manual split.
    atomicRecord = Column(JSONB, nullable=True)
    # composition_metadata: only set on composed rows. {rule_match_signature, llm_description_model,
    # llm_description_prompt_version, atomic_count, source_message_id} (spec §2.4).
    compositionMetadata = Column(JSONB, nullable=True)

    # v2.2 Counterparty — resolved work-relevant party (not envelope sender)
    counterpartyName = Column(String, nullable=True)
    counterpartyEmailOrDomain = Column(String, nullable=True)
    counterpartyKind = Column(SQLEnum(CounterpartyKind), nullable=True)
    # UI v4 (Oct 2026): several people on one waiting-on item. The primary holder stays in the
    # counterparty* columns above (reply / completion detection key on it); the others live here
    # as [{"name": str|None, "email": str|None}] for display, the panel and the follow-up Cc.
    extraHolders = Column(JSONB, nullable=True)

    # UI v4 "Owed to" (Oct 2026) — who is waiting on this commitment of YOURS, set by the
    # user (dashboard composer / panel header). Display-only for now: never feeds Gate C
    # (that is `ownership`, the project owner) and distinct from the architecture shadow
    # projection `owedToPersonId` below, which the projector overwrites from the
    # counterparty. NULL/NULL = owed to yourself.
    owedToName = Column(String, nullable=True)
    owedToEmail = Column(String, nullable=True)

    # WOO Responsibility Gate (Gate B) — set when a counterparty "waiting on others"
    # record was demoted to low_relevance because the counterparty action is handled
    # internally with nothing owed to / blocking the user ("dependency"), or the whole
    # context isn't the user's ("responsibility"). NULL = a normal record. Lets the
    # suppressed-WOO review list distinguish gate-hidden rows from naturally-decayed ones
    # (the 14-day decay sweep never touches these — it only demotes medium_active).
    suppressedByGate = Column(String(20), nullable=True)

    # Per-card project ownership (Sep 2026) — the Gate C verdict decided for THIS email:
    # {project_label, project_owner, user_is_owner, confidence, reasoning, source}.
    # source = "detection" (v2.9 tag) | "llm" (standalone Gate C) | "user" (correction).
    # NULL = not assessed (rows from before the column, manual adds, split/merge). The ⓘ
    # reads this, never the per-counterparty cache slot: one person owns several
    # projects, one per thread, and a slot is only a hint for the NEXT decision.
    ownership = Column(JSONB, nullable=True)

    # Spec A — relevance tier + engagement-based decay
    relevanceTier = Column(String(20), nullable=False, server_default=RelevanceTier.high.value)
    # Last engagement (confirm/edit/dismiss) — resets 14-day decay counter
    engagementResetAt = Column(DateTime(timezone=True), nullable=True)
    decayDayCount = Column(Integer, nullable=False, server_default="0")
    # Triggering event ID for every pipeline-initiated change. null on user-initiated.
    triggeringEventId = Column(UUID(as_uuid=True), nullable=True)
    # Prioritization v8 §3 — how due date was determined.
    # NOTE: must fit the longest DateSource value ("explicit_counterparty" = 21 chars);
    # was String(20) which truncated → crashed the scan transaction. Widened to 50.
    dateSource = Column(String(50), nullable=True)

    # Prioritization v8 §8 — partial-response lineage chain
    lineageChainId = Column(UUID(as_uuid=True), nullable=True)
    lineageGeneration = Column(Integer, nullable=False, server_default="0")

    # Prioritization v8 §4 — failed nudges drive deterministic trajectory drift
    failedNudgeCount = Column(Integer, nullable=False, server_default="0")

    # Project Architecture (Oct 2026) — shadow-only, all nullable. Initiatives live in their
    # own table (models/architecture.py) so live context matching and the Context Engine
    # never see them; primaryContextId keeps driving WOO/closure unchanged.
    initiativeId = Column(UUID(as_uuid=True), ForeignKey("initiatives.id", ondelete="SET NULL"), nullable=True)
    holderPersonId = Column(UUID(as_uuid=True), ForeignKey("person_entities.id", ondelete="SET NULL"), nullable=True)
    # Owed to: exactly one of person / named internal team / external organization.
    owedToPersonId = Column(UUID(as_uuid=True), ForeignKey("person_entities.id", ondelete="SET NULL"), nullable=True)
    owedToTeam = Column(String(40), nullable=True)
    owedToOrg = Column(String, nullable=True)
    requestedByPersonId = Column(UUID(as_uuid=True), ForeignKey("person_entities.id", ondelete="SET NULL"), nullable=True)
    requestedBySelf = Column(Boolean, nullable=True)  # holder promised unprompted
    waitingOnCommitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="SET NULL"), nullable=True)
    parentCommitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="SET NULL"), nullable=True)
    # Judgment fields. NULL = not yet classified (counted separately from "other").
    domain = Column(String(60), nullable=True)
    domainSubtype = Column(String(60), nullable=True)
    layer = Column(String(20), nullable=True)
    mode = Column(String(20), nullable=True)
    classificationOtherReasons = Column(JSONB, nullable=True)  # {"layer": "why none fit", ...}
    classifiedAt = Column(DateTime(timezone=True), nullable=True)
    classifierVersion = Column(String(40), nullable=True)

    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="commitments")
    primaryContext = relationship("Context", back_populates="commitments", foreign_keys=[primaryContextId])
    initiative = relationship("Initiative", foreign_keys=[initiativeId])
    events = relationship("CommitmentEventLog", back_populates="commitment", cascade="all, delete-orphan")

    __table_args__ = (
        Index("idx_commitment_user", "userId"),
        Index("idx_commitment_context", "primaryContextId"),
        Index("idx_commitment_status", "status"),
        Index("idx_commitment_source", "sourceType", "sourceId"),
        Index("idx_commitment_type", "type"),
        Index("idx_commitment_source_thread", "sourceThreadId"),
        Index("idx_commitment_lifecycle", "userId", "status", "expiredAt", "dismissedAt", "acceptedAt"),
        # v2.2: dashboard query narrows to user_commitment under the default GET filter.
        Index("idx_commitment_output_class", "userId", "outputClass", "status"),
        # v2.2: merge endpoint groups by source + counterparty (R1 + R2).
        Index("idx_commitment_merge_lookup", "userId", "sourceId", "counterpartyEmailOrDomain"),
        # Completion Detection: Ch2/Ch3 scan looks up open commitments by counterparty.
        Index("idx_commitment_open_lookup", "userId", "status", "counterpartyEmailOrDomain"),
        # Spec A: per-record evaluator loads open counterparty records on a context.
        Index("idx_commitment_relevance_tier", "userId", "outputClass", "relevanceTier", "status"),
        Index("idx_commitment_snoozed_until", "snoozedUntil"),
        # Prioritization v8 §8: lookup successor via lineage chain.
        Index("idx_commitment_lineage_chain", "lineageChainId"),
        Index("idx_commitment_initiative", "initiativeId"),
        Index("idx_commitment_waiting_on", "waitingOnCommitmentId"),
        Index("idx_commitment_parent", "parentCommitmentId"),
        Index("idx_commitment_holder_person", "holderPersonId"),
        Index("idx_commitment_owed_to_person", "owedToPersonId"),
        Index("idx_commitment_requested_by_person", "requestedByPersonId"),
    )


class CommitmentEventLog(Base):
    """Immutable append-only event log for commitments."""
    __tablename__ = "commitment_event_log"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    commitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="CASCADE"), nullable=True)
    contextId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    eventType = Column(SQLEnum(CommitmentEventType), nullable=False)
    actor = Column(String, nullable=True)  # Email or "system"
    payload = Column(JSONB, nullable=True)  # Event-specific data
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    # No updatedAt — append-only

    # Relationships
    commitment = relationship("Commitment", back_populates="events")
    context = relationship("Context")
    user = relationship("User")

    __table_args__ = (
        Index("idx_event_log_commitment", "commitmentId"),
        Index("idx_event_log_context", "contextId"),
        Index("idx_event_log_user", "userId"),
        Index("idx_event_log_type", "eventType"),
        Index("idx_event_log_created", "createdAt"),
    )


class Draft(Base):
    """Pre-commitment item the user is enriching before it graduates into a Task.

    Drafts hold partial information (deal/deadline/context) collected over time.
    The user reviews them in the Drafts tab, fills missing fields, and either
    graduates the draft into a Task (priority assigned) or dismisses it.
    """
    __tablename__ = "drafts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    title = Column(String(300), nullable=False)
    addedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    # Filled fields: { deal?: {label, value}, deadline?: str, context?: str }
    filledFields = Column(JSONB, nullable=True)
    # Missing fields: array of {"deal" | "deadline" | "context"}
    missingFields = Column(JSONB, nullable=True)

    # Detection signals — used to surface critical-yet-incomplete drafts
    isCustomerFacing = Column(Boolean, nullable=False, default=False, server_default="false")
    hasTemporalLanguage = Column(Boolean, nullable=False, default=False, server_default="false")
    hasExternalParty = Column(Boolean, nullable=False, default=False, server_default="false")

    # Lifecycle
    snoozedUntil = Column(DateTime(timezone=True), nullable=True)
    dismissedAt = Column(DateTime(timezone=True), nullable=True)
    graduatedTaskId = Column(UUID(as_uuid=True), nullable=True)

    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("idx_draft_user", "userId"),
        Index("idx_draft_active", "userId", "dismissedAt", "graduatedTaskId"),
        Index("idx_draft_snoozed", "snoozedUntil"),
    )
