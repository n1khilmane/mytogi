"""Signal / snapshot / priority / extraction-result schemas (deal intelligence)."""


from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models import (
    PriorityLevel,
)

# ============================================================================
# Signal Types for Deal Intelligence
# ============================================================================

class SignalType(str, Enum):
    """Types of signals that can be extracted from emails/meetings."""
    # Time Sensitivity
    explicit_deadline = "explicit_deadline"  # "Need this by Friday"
    implicit_deadline = "implicit_deadline"  # End of quarter, evaluation period

    # Stakeholder Power
    executive_involvement = "executive_involvement"  # CEO/VP added to thread
    new_stakeholder_appeared = "new_stakeholder_appeared"  # New person joins

    # Deal Stage Signals
    buying_signal = "buying_signal"  # Contract/pricing discussion
    risk_signal = "risk_signal"  # Competitor mention, budget concerns
    competitor_mention = "competitor_mention"  # Specific competitor named
    budget_discussion = "budget_discussion"  # Budget approval, funding

    # Sentiment
    positive_sentiment = "positive_sentiment"  # Enthusiasm, praise
    negative_sentiment = "negative_sentiment"  # Frustration, concerns

    # Actions
    direct_question = "direct_question"  # Question requiring response
    follow_up_request = "follow_up_request"  # Request to follow up
    technical_blocker = "technical_blocker"  # Technical issue blocking progress
    information_request = "information_request"  # Request for docs/info


class ExtractedSignal(BaseModel):
    """A single extracted signal from an email or meeting."""
    type: SignalType
    confidence: float = Field(..., ge=0.0, le=1.0, description="Confidence score 0-1")
    detail: Optional[str] = None  # Human-readable detail
    source_quote: Optional[str] = None  # Relevant quote from source

    class Config:
        from_attributes = True


# ============================================================================
# Deal Snapshot Schemas (Rolling Bounded Context)
# ============================================================================

class DealHealthRiskFactor(BaseModel):
    """A risk factor affecting deal health."""
    type: str  # "engagement_drop", "competitor_threat", "budget_concern"
    severity: str  # "low", "medium", "high"
    detail: str


class DealHealthPositiveSignal(BaseModel):
    """A positive signal for deal health."""
    type: str  # "champion_engaged", "buying_signal", "executive_sponsor"
    detail: str


class DealHealth(BaseModel):
    """Deal health tracking."""
    score: int = Field(50, ge=0, le=100)
    trend: str = "stable"  # "improving", "stable", "declining"
    riskFactors: List[DealHealthRiskFactor] = []
    positiveSignals: List[DealHealthPositiveSignal] = []


class SnapshotStakeholder(BaseModel):
    """Stakeholder info within a snapshot (bounded)."""
    email: str
    name: Optional[str] = None
    role: Optional[str] = None  # Title/role
    power: str = "unknown"  # StakeholderPower value
    sentiment: str = "neutral"  # ContactSentiment value
    lastContactAt: Optional[datetime] = None


class SnapshotThread(BaseModel):
    """Active thread summary within a snapshot (bounded)."""
    threadId: str
    subject: str
    summary: str
    pendingAction: Optional[str] = None


class SnapshotTask(BaseModel):
    """Open task within a snapshot (bounded)."""
    taskId: str
    title: str
    priority: str  # PriorityLevel value
    dueDate: Optional[datetime] = None


class SnapshotMeta(BaseModel):
    """Snapshot metadata."""
    dealId: str
    snapshotVersion: int
    lastUpdatedAt: datetime
    tokenCount: int = 0


class SnapshotDeal(BaseModel):
    """Core deal information in snapshot."""
    name: str
    value: Optional[float] = None
    stage: Optional[str] = None
    probability: Optional[float] = None
    expectedCloseDate: Optional[datetime] = None
    daysInCurrentStage: int = 0
    competitorsMentioned: List[str] = []


class SnapshotSentimentTrend(BaseModel):
    """Sentiment tracking over time."""
    current: float = 0.5  # 0-1 scale
    trend: str = "stable"  # "improving", "stable", "declining"


class SnapshotThreads(BaseModel):
    """Thread summaries in snapshot."""
    active: List[SnapshotThread] = []


class DealSnapshot(BaseModel):
    """
    Rolling Deal Snapshot - bounded context for AI processing.
    Max ~2000 tokens, enforced by SnapshotManager.
    """
    meta: SnapshotMeta
    deal: SnapshotDeal
    health: DealHealth = Field(default_factory=DealHealth)
    stakeholders: List[SnapshotStakeholder] = Field(default_factory=list, max_length=5)
    threads: SnapshotThreads = Field(default_factory=SnapshotThreads)
    openTasks: List[SnapshotTask] = Field(default_factory=list, max_length=5)
    sentimentTrend: SnapshotSentimentTrend = Field(default_factory=SnapshotSentimentTrend)

    class Config:
        from_attributes = True


class SnapshotDelta(BaseModel):
    """Changes to apply to a snapshot."""
    healthScoreChange: Optional[int] = None
    healthTrendChange: Optional[str] = None
    newRiskFactors: List[DealHealthRiskFactor] = []
    newPositiveSignals: List[DealHealthPositiveSignal] = []
    stakeholderUpdates: Dict[str, Dict[str, Any]] = {}  # email -> updates
    newStakeholders: List[SnapshotStakeholder] = []
    threadUpdates: Dict[str, Dict[str, Any]] = {}  # threadId -> updates
    newThreads: List[SnapshotThread] = []
    sentimentChange: Optional[float] = None
    competitorsMentioned: List[str] = []


# ============================================================================
# Priority Computation Schemas
# ============================================================================

class PriorityFactors(BaseModel):
    """Detailed breakdown of priority computation factors."""
    # Urgency factors (total 0-100)
    deadline_factor: int = 0  # 0-40 based on days until deadline
    risk_factor: int = 0  # 0-30 based on competitor/churn signals
    follow_up_factor: int = 0  # 0-20 based on days since last contact
    sentiment_decline_factor: int = 0  # 0-10 based on negative trend
    health_urgency_factor: int = 0  # 0-10 based on low deal health
    stage_staleness_factor: int = 0  # 0-8 based on days stuck in stage

    # Importance factors (total 0-100)
    deal_value_factor: int = 0  # 0-35 based on deal value
    stakeholder_power_factor: int = 0  # 0-25 based on who's involved
    deal_stage_factor: int = 0  # 0-20 based on stage
    buying_signal_factor: int = 0  # 0-15 based on purchase intent
    strategic_account_factor: int = 0  # 0-5 for named accounts


class PriorityComputation(BaseModel):
    """Result of priority computation."""
    urgencyScore: int = Field(..., ge=0, le=100)
    importanceScore: int = Field(..., ge=0, le=100)
    priorityLevel: PriorityLevel
    explanation: str
    factors: PriorityFactors


# ============================================================================
# Task Candidate from Signal Extraction
# ============================================================================

class TaskCandidate(BaseModel):
    """A potential task extracted from signals."""
    title: str
    description: Optional[str] = None
    suggestedDueDate: Optional[datetime] = None
    signals: List[ExtractedSignal]
    contextReasoning: Optional[str] = None
    signalIndices: Optional[List[int]] = None


# ============================================================================
# Signal Extraction Result
# ============================================================================

class SignalExtractionResult(BaseModel):
    """Complete result from signal extraction agent."""
    extractedSignals: List[ExtractedSignal]
    snapshotDelta: SnapshotDelta
    taskCandidates: List[TaskCandidate]
    threadSummary: Optional[str] = None
    pendingAction: Optional[str] = None


class StateExtractionResult(BaseModel):
    """Result from the new state extractor (rolling deal-intelligence updates).

    Owned by `services/intelligence/state_extractor.py`. Replaces the
    state-update side of legacy SignalExtractionResult — does NOT include
    extractedSignals or taskCandidates (those concerns moved to the
    commitment_detector pipeline).
    """
    snapshotDelta: SnapshotDelta
    threadSummary: Optional[str] = None
    pendingAction: Optional[str] = None


# User schemas
