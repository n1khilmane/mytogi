"""Project Architecture (Oct 2026): Initiative + unified History.

Initiatives get their own table rather than overloading `contexts`: every context a user
owns is listed by `GET /contexts` and the review-queue / Gate A lists, swept by the hourly
active-state job (app/jobs/tasks.py) and read by the cadence resolver, and post_processor
reuses contexts by counterparty, so a shadow initiative stored there would leak into
today's behaviour. `contextId` links an initiative to the existing deal/project context
when one matches.

History is separate from commitment_event_log on purpose — that log drives today's
pipeline and its ~70 event types stay untouched. This table carries the spec's History
contract: every property change (old → new, with actor) plus the six lifecycle events.
Every row where actorType = "person" overrides a Togi guess and doubles as a training pair.

String columns hold values from services/architecture/taxonomy.py (lists are reviewed
quarterly, so no DB enums).
"""


import uuid

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class Organization(Base):
    """A company using Togi. Users join one lazily (by email domain) so org-wide views —
    the manager view, owners who are other users — can span users without changing the
    per-user scoping of every existing table. Settings here are per-company config:
    the internal-domain allowlist and overrides of taxonomy defaults."""
    __tablename__ = "organizations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    # Internal vs external: email domain against this allowlist (subsidiaries, contractors)
    # plus individual addresses (partners on personal addresses). Person.isInternal overrides.
    domains = Column(JSONB, nullable=False, server_default="[]")
    internalEmails = Column(JSONB, nullable=False, server_default="[]")
    # Per-company overrides of taxonomy defaults, e.g. {"teamToFunction": {...}, "productLines": [...]}
    settings = Column(JSONB, nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class Initiative(Base):
    """The named thing work is organized around: relationship, project or operation."""
    __tablename__ = "initiatives"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    initiativeType = Column(String(20), nullable=True)  # relationship|project|operation|other; NULL = not classified
    otherReason = Column(Text, nullable=True)  # one-line reason when initiativeType = other
    ownerPersonId = Column(UUID(as_uuid=True), ForeignKey("person_entities.id", ondelete="SET NULL"), nullable=True)
    ownerConfirmedAt = Column(DateTime(timezone=True), nullable=True)  # NULL = proposed owner (alert after a few days)
    status = Column(String(20), nullable=True)  # project: proposed|active|paused|done; operation: active; relationship: read from CRM
    targetDate = Column(DateTime(timezone=True), nullable=True)  # projects only
    recurrence = Column(String(20), nullable=True)  # operations: weekly|monthly|quarterly|none
    productLine = Column(String(40), nullable=True)
    country = Column(String(60), nullable=True)  # counterparty's country; Region is derived, never stored
    contextId = Column(UUID(as_uuid=True), ForeignKey("contexts.id", ondelete="SET NULL"), nullable=True)
    crmDealId = Column(String, nullable=True)
    crmCompanyId = Column(String, nullable=True)
    aliases = Column(JSONB, nullable=True)  # ["OptiCat launch", "OCS launch", "the launch"]
    # Relationship identity — set once from the first requester; display name
    # "Company · Contact · Product · Use case" until a CRM deal name replaces it.
    relCompany = Column(String, nullable=True)
    relContact = Column(String, nullable=True)
    relProduct = Column(String, nullable=True)
    relUseCase = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    seenAt = Column(DateTime(timezone=True), nullable=True)  # NULL = marked "new" for the owner
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    owner = relationship("PersonEntity", foreign_keys=[ownerPersonId])
    context = relationship("Context", foreign_keys=[contextId])

    __table_args__ = (
        Index("idx_initiative_user", "userId"),
        Index("idx_initiative_owner", "ownerPersonId"),
        Index("idx_initiative_context", "contextId"),
    )


class ArchitectureHistory(Base):
    """Append-only. kind = "change" (field/oldValue/newValue) or "event" (eventName)."""
    __tablename__ = "architecture_history"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    entityType = Column(String(20), nullable=False)  # commitment|initiative|person
    entityId = Column(UUID(as_uuid=True), nullable=False)  # no FK: rows outlive their entity
    kind = Column(String(10), nullable=False)  # change|event
    field = Column(String(60), nullable=True)
    oldValue = Column(JSONB, nullable=True)
    newValue = Column(JSONB, nullable=True)
    eventName = Column(String(20), nullable=True)  # created|accepted|acknowledged|done|dropped|withdrawn|nudge|blocked|unblocked|due_changed
    actorType = Column(String(10), nullable=False)  # togi|person|external
    actorRef = Column(String, nullable=True)  # person id / email / system name
    payload = Column(JSONB, nullable=True)
    occurredAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())  # when it happened (may be the email's date)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_arch_history_entity", "entityType", "entityId", "occurredAt"),
        Index("idx_arch_history_user", "userId"),
        # One "created" event per entity: overlapping shadow runs can't double-project.
        Index("uq_arch_history_created", "entityType", "entityId", unique=True,
              postgresql_where=text(""""kind" = 'event' AND "eventName" = 'created'""")),
    )


class ArchitectureMessage(Base):
    """Addressing of each scanned email (From / To / Cc), captured in shadow mode only.
    The live pipeline keeps these headers in memory; the To-vs-CC rules (fan-out per
    addressee, CC gets nothing) need them after the fact."""
    __tablename__ = "architecture_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    messageId = Column(String, nullable=False)  # Gmail id == Commitment.sourceId
    threadId = Column(String, nullable=True)
    direction = Column(String(10), nullable=False)  # inbound|sent
    fromEmail = Column(String, nullable=True)
    toEmails = Column(JSONB, nullable=False, server_default="[]")
    ccEmails = Column(JSONB, nullable=False, server_default="[]")
    sentAt = Column(DateTime(timezone=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("userId", "messageId", name="uq_arch_message_user_message"),
        Index("idx_arch_message_thread", "userId", "threadId"),
    )
