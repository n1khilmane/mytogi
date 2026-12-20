"""Counterparty evaluation + responsibility/reply-history models."""


import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class CounterpartyRecordEvaluation(Base):
    """Per-record evaluation output + Coverage Gate decision (Spec A §Pipeline Structure).

    One row per (triggeringMessageId, commitmentId) — captures what the per-record
    evaluator decided AND optionally the subsequent Coverage Gate decision for the
    same triggering message. Coverage Gate rows have commitmentId=null and
    coverageGateFired=true (they don't belong to any single record).

    downstreamOutcome is backfilled later for the training signal:
      - false_positive: coverageGateDecision='gap' → new record → dismissed by user
      - false_negative: coverageGateDecision='covered' → user manually created record
                         on same thread within 14 days
      - true_positive: confirmed via user action or subsequent matching close
    """
    __tablename__ = "counterparty_record_evaluations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    commitmentId = Column(UUID(as_uuid=True), ForeignKey("commitments.id", ondelete="CASCADE"), nullable=True)
    contextId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    triggeringMessageId = Column(String, nullable=True)
    evaluationDecision = Column(String(30), nullable=False)  # EvaluationDecision values
    decisionConfidence = Column(Float, nullable=True)
    invocationId = Column(UUID(as_uuid=True), nullable=True)
    coverageGateFired = Column(Boolean, nullable=False, server_default="false")
    coverageGateDecision = Column(String(20), nullable=True)   # 'covered' | 'gap'
    coverageGateConfidence = Column(Float, nullable=True)
    downstreamOutcome = Column(String(30), nullable=True)
    payload = Column(JSONB, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_record_eval_user_created", "userId", "createdAt"),
        Index("idx_record_eval_commitment", "commitmentId"),
        Index("idx_record_eval_message", "triggeringMessageId"),
        Index("idx_record_eval_coverage", "coverageGateFired", "coverageGateDecision"),
    )


class UserResponsibilityProfile(Base):
    """User's role, priorities, and reporting structure for priority scoring."""
    __tablename__ = "user_responsibility_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    roleDescription = Column(Text, nullable=True)  # "Technical Sales Engineer", free text
    coreAreas = Column(JSONB, nullable=True)  # ["Customer deal execution", "GTM strategy", ...] (3-7)
    quarterlyPriorities = Column(JSONB, nullable=True)  # ["Close Acme deal", "Launch Q1 pricing"] (2-4)
    reportingStructure = Column(JSONB, nullable=True)  # {reports_to: {name: "...", title: "..."}}
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="responsibilityProfile")

    __table_args__ = (
        Index("idx_resp_profile_user", "userId"),
    )


class SenderReplyHistory(Base):
    """Tracks domains the user has replied to. Backs Pass 1 Rule 1h.

    A domain in this table means the user has previously sent at least one message
    to a recipient on that domain — i.e. it is NOT a cold outbound from our side,
    so inbound from that domain should not be killed by 1h."""
    __tablename__ = "sender_reply_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    senderDomain = Column(String, nullable=False)
    firstRepliedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    lastRepliedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    replyCount = Column(Integer, nullable=False, default=1)

    user = relationship("User", back_populates="senderReplyHistory")

    __table_args__ = (
        UniqueConstraint("userId", "senderDomain", name="uq_sender_reply_user_domain"),
        Index("idx_sender_reply_user_domain", "userId", "senderDomain"),
    )
