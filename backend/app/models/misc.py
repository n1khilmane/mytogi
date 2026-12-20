"""Supporting models: LLM cache, person entities, cadence defaults, org charts, access log."""


import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.database import Base


class LlmDescriptionCache(Base):
    """v2.2 §3.5 — cache for composed-commitment description LLM calls.

    24h TTL applied lazily at read time. Key is SHA-256(sorted atomic descriptions +
    counterparty_id + composed type). Survives restarts; shared across workers.
    """
    __tablename__ = "llm_description_cache"

    key = Column(String(64), primary_key=True)  # SHA-256 hex digest
    response = Column(Text, nullable=False)
    modelName = Column(String(80), nullable=True)
    promptVersion = Column(String(40), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_description_cache_created", "createdAt"),  # For TTL sweep
    )


class PersonEntity(Base):
    """Resolved identity across systems (email, CRM, Slack, meetings)."""
    __tablename__ = "person_entities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    canonicalEmail = Column(String, nullable=False)
    displayName = Column(String, nullable=True)
    identities = Column(JSONB, nullable=True)  # {emails: [...], slack_handles: [...], hubspot_contact_id: "..."}
    accountId = Column(UUID(as_uuid=True), ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True)
    roleClassification = Column(String, nullable=True)  # executive, decision_maker, influencer, end_user, unknown
    # Follow-up Execution (Spec 5) — confidence of the lazily-inferred roleClassification
    # (high|medium|low). Populated on the counterparty's first follow-up.
    roleConfidence = Column(String(10), nullable=True)
    communicationBaseline = Column(JSONB, nullable=True)  # Response latency norms
    # Spec A — single-click override of internal/external classification. Globally
    # applied to future detections involving this person. null = no override.
    counterpartyKindOverride = Column(String(20), nullable=True)
    # Project Architecture (Oct 2026) — Person fields; all nullable, shadow-only.
    roleTitle = Column(String, nullable=True)  # from signature, CRM or directory
    team = Column(String(40), nullable=True)  # internal only; function follows via taxonomy.TEAM_TO_FUNCTION
    reportsToPersonId = Column(UUID(as_uuid=True), ForeignKey("person_entities.id", ondelete="SET NULL"), nullable=True)
    territory = Column(JSONB, nullable=True)  # ["Germany", "Austria"] — sales roles
    responsibilities = Column(Text, nullable=True)  # judgment: a few lines of what they're accountable for
    responsibilitiesSource = Column(String(20), nullable=True)  # profile|inferred|confirmed
    isInternal = Column(Boolean, nullable=True)  # NULL = undecided; domain allowlist decides, this overrides
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="personEntities")
    account = relationship("Account", back_populates="personEntities")

    __table_args__ = (
        UniqueConstraint("userId", "canonicalEmail", name="uq_person_entity_user_email"),
        Index("idx_person_entity_user", "userId"),
        Index("idx_person_entity_account", "accountId"),
        Index("idx_person_entity_reports_to", "reportsToPersonId"),
    )


class CadenceDefault(Base):
    """User-defined cadence (business days) for envisioned-timeline T2 resolution.

    Prioritization v8 §3 — resolution order at scoring time:
        context override > account override > user-type default > system default.

    The `scope` field discriminates which level the row applies to:
      - scope='user' + contextType='deal' → user-level default for all deals
      - scope='account' + scopeRefId=<accountId> → account-level override
      - scope='context' + scopeRefId=<contextId> → context-level override

    System defaults (active sales 3bd, customer eval align stated, procurement 7bd,
    internal 2bd, partner 5bd) live in code, not in this table.
    """
    __tablename__ = "cadence_defaults"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    scope = Column(String(20), nullable=False)         # user | account | context
    scopeRefId = Column(UUID(as_uuid=True), nullable=True)
    contextType = Column(String(40), nullable=True)    # used when scope='user' for type defaults
    cadenceDays = Column(Integer, nullable=False)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("userId", "scope", "scopeRefId", "contextType",
                         name="uq_cadence_defaults_scope"),
        Index("idx_cadence_defaults_user_scope", "userId", "scope"),
    )


class UserOrgChart(Base):
    """Per-user uploaded org chart. Members feed the detection prompt's
    ORG MEMBERS DIRECTORY block so Gate 2 can suppress commitments addressed
    to a colleague that the LLM would otherwise misattribute to the user."""
    __tablename__ = "user_org_charts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    userId = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)

    sourceFormat = Column(String(10), nullable=False)  # 'json'|'html'|'csv'
    sourceFilename = Column(String(255), nullable=True)

    members = Column(JSONB, nullable=False)  # [{name,email,title,managerEmail,dept}]
    memberCount = Column(Integer, nullable=False, server_default="0")

    parsedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updatedAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("userId", name="uq_user_org_chart_user"),
        Index("idx_user_org_chart_user", "userId"),
    )


class AccessLog(Base):
    """SEC-11: one row each time a team member opens a customer's content (ticket detail,
    replay prompt, attachment). Plain UUID columns, no FKs: the audit trail must outlive
    both the actor's and the data owner's accounts."""
    __tablename__ = "access_log"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    actorUserId = Column(UUID(as_uuid=True), nullable=False)       # who opened it
    subjectUserId = Column(UUID(as_uuid=True), nullable=True)      # whose data
    endpoint = Column(String(120), nullable=False)                 # e.g. "GET /api/feedback/dashboard/{id}"
    resourceType = Column(String(40), nullable=True)               # feedback | attachment | invocation
    resourceId = Column(UUID(as_uuid=True), nullable=True)
    createdAt = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        Index("idx_access_log_subject_created", "subjectUserId", "createdAt"),
        Index("idx_access_log_actor_created", "actorUserId", "createdAt"),
    )
