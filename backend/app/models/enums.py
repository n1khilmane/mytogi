"""Enum types shared by all model modules."""


import enum


class PriorityLevel(str, enum.Enum):
    """Priority levels P0-P4 for signal-based prioritization."""
    P0 = "P0"  # Must act TODAY or deal risk increases
    P1 = "P1"  # Act soon; blocks progress
    P2 = "P2"  # Important but non-blocking
    P3 = "P3"  # Useful follow-up
    P4 = "P4"  # Low-value / optional


class StakeholderPower(str, enum.Enum):
    """Stakeholder power levels for contacts."""
    unknown = "unknown"
    end_user = "end_user"
    influencer = "influencer"
    champion = "champion"
    decision_maker = "decision_maker"
    executive = "executive"


class ContactSentiment(str, enum.Enum):
    """Contact sentiment tracking."""
    negative = "negative"
    neutral = "neutral"
    positive = "positive"


class ThreadStatus(str, enum.Enum):
    """Email thread status."""
    active = "active"
    waiting = "waiting"
    closed = "closed"


class SignalSourceType(str, enum.Enum):
    """Source type for signal logs."""
    email = "email"
    meeting = "meeting"
    hubspot = "hubspot"
    manual = "manual"


class TaskStatus(str, enum.Enum):
    """Task status values."""
    not_categorized = "not_categorized"
    needs_attention = "needs_attention"
    pending = "pending"
    scheduled = "scheduled"
    completed = "completed"


class TaskSource(str, enum.Enum):
    """Task source types."""
    email = "email"
    meeting = "meeting"
    manual = "manual"
    csv_import = "csv_import"


class UserRole(str, enum.Enum):
    """User roles."""
    sdr = "sdr"
    standard = "standard"
    sm = "sm"


class CommitmentType(str, enum.Enum):
    """Commitment type classification from detection."""
    standard = "standard"
    response = "response"
    received = "received"
    dependency = "dependency"
    closure_event = "closure_event"
    conditional = "conditional"
    constraint = "constraint"
    meeting_prep = "meeting_prep"
    follow_up_pending = "follow_up_pending"


class AccountType(str, enum.Enum):
    """Account organization type."""
    customer = "customer"
    partner = "partner"
    distributor = "distributor"
    kol = "kol"
    collaborator = "collaborator"
    regulatory_body = "regulatory_body"


class ContextType(str, enum.Enum):
    """Context container type."""
    program = "program"
    project = "project"
    deal = "deal"


class CommitmentStatus(str, enum.Enum):
    """Commitment lifecycle status.

    For counterparty dependency records (outputClass=counterparty_commitment) the
    Feedback Signal Standards / Spec 2 status schema maps onto these values:
      current  -> detected | pending   (open, eligible for follow-up)
      closed   -> completed | dismissed (terminal)
    plus the two holding statuses below (non-current, non-closed; ineligible for
    follow-up). Precedence when both arise: closure_pending_review > stale_pending_validation.
    See services/intelligence/dependency_status.py for predicates.
    """
    detected = "detected"
    pending = "pending"
    completed = "completed"
    dismissed = "dismissed"
    escalated = "escalated"
    # Holding statuses for counterparty dependencies (Spec 2 system-of-record schema).
    closure_pending_review = "closure_pending_review"      # low closure_confidence suggestion pending (Spec 4)
    stale_pending_validation = "stale_pending_validation"  # open past staleness threshold (Spec 5)


class CommitmentDirection(str, enum.Enum):
    """Whether commitment was made or received by user."""
    made = "made"
    received = "received"


class CommitmentExplicitness(str, enum.Enum):
    """Whether commitment was explicit or implicit."""
    explicit = "explicit"
    implicit = "implicit"


class CommitmentEventType(str, enum.Enum):
    """Event types for the commitment event log."""
    detected = "detected"
    contextualized = "contextualized"
    priority_scored = "priority_scored"
    status_changed = "status_changed"
    dependency_created = "dependency_created"
    dependency_resolved = "dependency_resolved"
    agent_action = "agent_action"
    human_action = "human_action"
    escalated = "escalated"
    # v2.2 Composition Layer
    composition_decision = "composition_decision"
    composition_composed = "composition_composed"
    composition_split = "composition_split"
    composition_manual_merge = "composition_manual_merge"
    composition_description_fallback = "composition_description_fallback"
    constraint_orphan_discarded = "constraint_orphan_discarded"
    classifier_invalid_output_class = "classifier_invalid_output_class"
    # Completion Detection (V1)
    completion_manual = "completion_manual"
    completion_auto_closed = "completion_auto_closed"
    completion_confirm_prompted = "completion_confirm_prompted"
    completion_confirm_viewed = "completion_confirm_viewed"
    completion_confirm_accepted = "completion_confirm_accepted"
    completion_confirm_dismissed = "completion_confirm_dismissed"
    completion_confirm_expired = "completion_confirm_expired"
    completion_partial_prompted = "completion_partial_prompted"
    completion_undo = "completion_undo"
    # Counterparty Commitment Detection (Spec A)
    counterparty_record_evaluated = "counterparty_record_evaluated"
    counterparty_record_updated = "counterparty_record_updated"
    counterparty_record_closed_terminal = "counterparty_record_closed_terminal"
    counterparty_record_closed_with_successor = "counterparty_record_closed_with_successor"
    counterparty_record_resurrected = "counterparty_record_resurrected"
    counterparty_record_decayed = "counterparty_record_decayed"
    coverage_gate_decision = "coverage_gate_decision"
    counterparty_record_new = "counterparty_record_new"
    counterparty_record_dismissed = "counterparty_record_dismissed"
    counterparty_kind_overridden = "counterparty_kind_overridden"
    # Context active state
    context_state_changed = "context_state_changed"
    context_no_detection_flagged = "context_no_detection_flagged"
    context_no_detection_cleared = "context_no_detection_cleared"
    context_soft_linked = "context_soft_linked"
    # Prioritization v8 §8 partial-response lineage
    partial_response_successor_spawned = "partial_response_successor_spawned"
    # Closure undo cascade
    counterparty_record_change_reverted = "counterparty_record_change_reverted"
    # Counterparty Commitment Completion Detection (Spec 4)
    closure_suggested_low_confidence = "closure_suggested_low_confidence"
    closure_suggestion_confirmed = "closure_suggestion_confirmed"
    closure_suggestion_dismissed = "closure_suggestion_dismissed"
    closure_suggestion_expired = "closure_suggestion_expired"
    closure_rejected = "closure_rejected"                      # high-confidence closure reopened
    closure_undone_counterparty = "closure_undone_counterparty"
    context_completion_cascaded = "context_completion_cascaded"
    date_update_suggested = "date_update_suggested"
    closure_engagement_state_transition = "closure_engagement_state_transition"
    dependency_closed = "dependency_closed"                   # counterparty fulfillment close (any channel)
    # Follow-up Execution (Spec 5)
    follow_up_draft_generated = "follow_up_draft_generated"
    follow_up_sent = "follow_up_sent"
    follow_up_failed = "follow_up_failed"
    follow_up_rejected = "follow_up_rejected"
    follow_up_reject_closure_correction = "follow_up_reject_closure_correction"
    follow_up_superseded = "follow_up_superseded"
    manual_follow_up_detected = "manual_follow_up_detected"
    follow_up_staleness_prompted = "follow_up_staleness_prompted"
    # WOO follow-up snooze (user postpones the nudge; auto-wakes on counterparty reply)
    follow_up_snoozed = "follow_up_snoozed"
    follow_up_snooze_woke = "follow_up_snooze_woke"


class ClosureChannel(str, enum.Enum):
    """How a commitment was closed. Persisted on Commitment.closureChannel."""
    manual = "manual"
    outbound_match = "outbound_match"
    inbound_implicit = "inbound_implicit"
    task_cascade = "task_cascade"
    # Counterparty Commitment Completion Detection (Spec 4)
    user_action = "user_action"                    # Channel 1 (dismiss / fulfilled-now-on-me / context-completed)
    inbound_signal_match = "inbound_signal_match"  # Channel 2 (counterparty inbound fulfilled the dependency)


class ClosureReason(str, enum.Enum):
    """Why a counterparty dependency closed (Spec 4 — Closure Event Output).
    Persisted on Commitment.closureReason."""
    context_completed = "context_completed"
    ball_transferred_out_of_system = "ball_transferred_out_of_system"
    user_dismissed = "user_dismissed"
    inbound_signal_match = "inbound_signal_match"
    user_marked_fulfilled = "user_marked_fulfilled"   # Follow-up Execution "counterparty already responded" reject
    unspecified = "unspecified"


class ClosureEngagementState(str, enum.Enum):
    """User interaction state on a counterparty closure (Spec 4 — Engagement State).
    Global per closure; stored on Commitment.closureEngagementState; surfaces render it."""
    pending = "pending"
    confirmed = "confirmed"
    undone = "undone"
    rejected = "rejected"


class FollowupDraftStatus(str, enum.Enum):
    """Follow-up draft state machine (Spec 5 — State Machines).
    none → generating → ready → (sent | rejected | superseded);
    ready → awaiting_mark_sent → (sent | rejected | superseded | timeout→ready)."""
    generating = "generating"
    ready = "ready"
    awaiting_mark_sent = "awaiting_mark_sent"
    sent = "sent"
    rejected = "rejected"
    superseded = "superseded"


class FollowupAutoDraft(str, enum.Enum):
    """Per-counterparty auto-draft preference (Spec 5 — Counterparty-Level Settings).
    Global per counterparty in v1."""
    yes = "yes"
    no = "no"
    surface_only = "surface_only"   # equivalent to No + explicit "follow-up needed" prompt


class OutputClass(str, enum.Enum):
    """v2.2 routing class — set by classifier per atomic, drives Layer 3 routing."""
    user_commitment = "user_commitment"
    counterparty_commitment = "counterparty_commitment"  # Reserved; not emitted on inbound
    context_event = "context_event"
    deferred_intent = "deferred_intent"


class CompositionOrigin(str, enum.Enum):
    """v2.2 origin of a commitment row — single atomic vs composed vs manual merge."""
    single_atomic = "single_atomic"
    composed = "composed"
    manual_merge = "manual_merge"


class CounterpartyKind(str, enum.Enum):
    """v2.2 counterparty classification — drives R3 context resolution."""
    external = "external"   # Counterparty domain not in user's org_domains
    internal = "internal"   # Counterparty domain in user's org_domains
    sentinel = "sentinel"   # Internal-only work, no specific counterparty


class RelevanceTier(str, enum.Enum):
    """Relevance tier on a counterparty record (Spec A — Decay of Unengaged Records)."""
    high = "high"                       # high-confidence, authoritative
    medium_active = "medium_active"     # medium-confidence, days 0-14 since engagement
    low_relevance = "low_relevance"     # decayed (day 14+), candidate context only


class ContextActiveState(str, enum.Enum):
    """Context active state machine (Spec A — Context Active Determination)."""
    active = "active"
    dormant = "dormant"
    closed = "closed"
    soft_linked = "soft_linked"


class DateSource(str, enum.Enum):
    """How the due date was determined (Prioritization v8 §3 envisioned timeline)."""
    explicit = "explicit"               # T1: explicit signal from message
    inferred_T1 = "inferred_T1"         # T1 secondary: stated counterparty timeline
    inferred_T2 = "inferred_T2"         # T2: cadence-resolved (user override / system default)
    user_T3 = "user_T3"                 # T3: user manually set
    explicit_counterparty = "explicit_counterparty"  # Spec 4 date_update_suggested — counterparty stated a new date


class EvaluationDecision(str, enum.Enum):
    """Per-record evaluation output (Spec A — Pipeline Structure §1).

    Fulfillment vs. reshape boundary (Spec 2/4): close_terminal was split so that
    fulfillment (counterparty did the thing) routes to the Counterparty Commitment
    Completion Detection spec, while reshape/cancellation stays in this pipeline.
      close_fulfilled       -> satisfied AS FRAMED -> Spec 4 closure machinery
      close_moot            -> ask cancelled/irrelevant, NOT fulfilled, no successor
      close_with_successor  -> reshaped ask (picture correction) -> spawn successor
    close_terminal retained as a back-compat alias mapped to close_moot.
    """
    update = "update"
    close_fulfilled = "close_fulfilled"
    close_moot = "close_moot"
    close_terminal = "close_terminal"   # deprecated alias → close_moot (back-compat)
    close_with_successor = "close_with_successor"
    no_change = "no_change"
    new_record = "new_record"
    resurrect = "resurrect"


class CadenceScope(str, enum.Enum):
    """Cadence default scope discriminator."""
    user = "user"
    account = "account"
    context = "context"


class FeedbackType(str, enum.Enum):
    dismiss = "dismiss"
    edit = "edit"
    false_negative = "false_negative"
    # Cross-spec feedback (Feedback Signal Standards) — counterparty pipeline corrections
    confirm = "confirm"
    reject = "reject"
    undo = "undo"
    reopen = "reopen"
    # Feedback tracker: tickets the team files by hand (New feedback form, Canny import)
    manual_ui = "manual_ui"
    manual_backend = "manual_backend"


class FailureStage(str, enum.Enum):
    kill_filter = "kill_filter"
    detection = "detection"
    scoring = "scoring"
    dedup = "dedup"
    unknown = "unknown"
