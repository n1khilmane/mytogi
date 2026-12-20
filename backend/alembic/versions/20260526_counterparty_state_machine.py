"""counterparty state machine — relevance tiers, context active state, cadence defaults, partial-response lineage, per-record evaluation log

Adds:
- Commitment columns: relevanceTier, triggeringEventId, dateSource, engagementResetAt,
  decayDayCount, lineageChainId, lineageGeneration, trajectoryScore, penaltyScore
- Context columns: activeState, activeStateChangedAt, activeStateConfidence,
  isNoDetection, softLinkedFromId, lastEvaluatedAt
- PersonEntity column: counterpartyKindOverride
- New table: cadence_defaults (scope-discriminated user/account/context)
- New table: counterparty_record_evaluations (per-record decision + Coverage Gate)
- New CommitmentEventType enum values for counterparty pipeline events

Revision ID: e8f5b3d2c1a0
Revises: d7f4a2c1b9e0
Create Date: 2026-05-26
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'e8f5b3d2c1a0'
down_revision = 'd7f4a2c1b9e0'
branch_labels = None
depends_on = None


_NEW_EVENT_TYPES = [
    # Counterparty per-record evaluation
    "counterparty_record_evaluated",
    "counterparty_record_updated",
    "counterparty_record_closed_terminal",
    "counterparty_record_closed_with_successor",
    "counterparty_record_resurrected",
    "counterparty_record_decayed",
    "coverage_gate_decision",
    "counterparty_record_new",
    "counterparty_record_dismissed",
    "counterparty_kind_overridden",
    # Context active state
    "context_state_changed",
    "context_no_detection_flagged",
    "context_no_detection_cleared",
    "context_soft_linked",
    # Partial-response lineage (Prioritization v8 §8)
    "partial_response_successor_spawned",
    # Closure undo cascade
    "counterparty_record_change_reverted",
]


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def _has_table(insp, table: str) -> bool:
    try:
        return insp.has_table(table)
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === commitments: relevance tier, triggering event, date source, decay, lineage, sub-scores ===
    if not _has_column(insp, 'commitments', 'relevanceTier'):
        op.add_column(
            'commitments',
            sa.Column('relevanceTier', sa.String(length=20), nullable=False, server_default='high'),
        )
    if not _has_column(insp, 'commitments', 'triggeringEventId'):
        op.add_column(
            'commitments',
            sa.Column('triggeringEventId', postgresql.UUID(as_uuid=True), nullable=True),
        )
        # FK is intentionally not enforced as a constraint to avoid circular delete
        # ordering with commitment_event_log (which itself FKs back to commitments).
    if not _has_column(insp, 'commitments', 'dateSource'):
        op.add_column(
            'commitments',
            sa.Column('dateSource', sa.String(length=20), nullable=True),
        )
    if not _has_column(insp, 'commitments', 'engagementResetAt'):
        op.add_column(
            'commitments',
            sa.Column('engagementResetAt', postgresql.TIMESTAMP(timezone=True), nullable=True),
        )
    if not _has_column(insp, 'commitments', 'decayDayCount'):
        op.add_column(
            'commitments',
            sa.Column('decayDayCount', sa.Integer(), nullable=False, server_default='0'),
        )
    if not _has_column(insp, 'commitments', 'lineageChainId'):
        op.add_column(
            'commitments',
            sa.Column('lineageChainId', postgresql.UUID(as_uuid=True), nullable=True),
        )
    if not _has_column(insp, 'commitments', 'lineageGeneration'):
        op.add_column(
            'commitments',
            sa.Column('lineageGeneration', sa.Integer(), nullable=False, server_default='0'),
        )
    if not _has_column(insp, 'commitments', 'trajectoryScore'):
        op.add_column(
            'commitments',
            sa.Column('trajectoryScore', sa.Integer(), nullable=True),
        )
    if not _has_column(insp, 'commitments', 'penaltyScore'):
        op.add_column(
            'commitments',
            sa.Column('penaltyScore', sa.Integer(), nullable=True),
        )
    if not _has_column(insp, 'commitments', 'failedNudgeCount'):
        op.add_column(
            'commitments',
            sa.Column('failedNudgeCount', sa.Integer(), nullable=False, server_default='0'),
        )

    if not _has_index(insp, 'commitments', 'idx_commitment_relevance_tier'):
        op.create_index(
            'idx_commitment_relevance_tier',
            'commitments',
            ['userId', 'outputClass', 'relevanceTier', 'status'],
            unique=False,
        )
    if not _has_index(insp, 'commitments', 'idx_commitment_lineage_chain'):
        op.create_index(
            'idx_commitment_lineage_chain',
            'commitments',
            ['lineageChainId'],
            unique=False,
        )

    # === contexts: active state machine, no-detection flag, soft-link ===
    if not _has_column(insp, 'contexts', 'activeState'):
        op.add_column(
            'contexts',
            sa.Column('activeState', sa.String(length=20), nullable=False, server_default='active'),
        )
    if not _has_column(insp, 'contexts', 'activeStateChangedAt'):
        op.add_column(
            'contexts',
            sa.Column('activeStateChangedAt', postgresql.TIMESTAMP(timezone=True), nullable=True),
        )
    if not _has_column(insp, 'contexts', 'activeStateConfidence'):
        op.add_column(
            'contexts',
            sa.Column('activeStateConfidence', sa.Float(), nullable=True),
        )
    if not _has_column(insp, 'contexts', 'isNoDetection'):
        op.add_column(
            'contexts',
            sa.Column('isNoDetection', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        )
    if not _has_column(insp, 'contexts', 'softLinkedFromId'):
        op.add_column(
            'contexts',
            sa.Column('softLinkedFromId', postgresql.UUID(as_uuid=True), nullable=True),
        )
    if not _has_column(insp, 'contexts', 'lastEvaluatedAt'):
        op.add_column(
            'contexts',
            sa.Column('lastEvaluatedAt', postgresql.TIMESTAMP(timezone=True), nullable=True),
        )

    if not _has_index(insp, 'contexts', 'idx_context_active_state'):
        op.create_index(
            'idx_context_active_state',
            'contexts',
            ['userId', 'activeState'],
            unique=False,
        )
    if not _has_index(insp, 'contexts', 'idx_context_no_detection'):
        op.create_index(
            'idx_context_no_detection',
            'contexts',
            ['userId', 'isNoDetection'],
            unique=False,
        )

    # === person_entities: internal/external override (Spec A §Internal/External) ===
    if not _has_column(insp, 'person_entities', 'counterpartyKindOverride'):
        op.add_column(
            'person_entities',
            sa.Column('counterpartyKindOverride', sa.String(length=20), nullable=True),
        )

    # === cadence_defaults (Prioritization §3 envisioned timeline T2) ===
    if not _has_table(insp, 'cadence_defaults'):
        op.create_table(
            'cadence_defaults',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('scope', sa.String(length=20), nullable=False),  # user | account | context
            sa.Column('scopeRefId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('contextType', sa.String(length=40), nullable=True),
            sa.Column('cadenceDays', sa.Integer(), nullable=False),
            sa.Column('createdAt', postgresql.TIMESTAMP(timezone=True),
                      nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', postgresql.TIMESTAMP(timezone=True),
                      nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('userId', 'scope', 'scopeRefId', 'contextType',
                                name='uq_cadence_defaults_scope'),
            sa.Index('idx_cadence_defaults_user_scope', 'userId', 'scope'),
        )

    # === counterparty_record_evaluations (per-record decision + Coverage Gate) ===
    if not _has_table(insp, 'counterparty_record_evaluations'):
        op.create_table(
            'counterparty_record_evaluations',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('commitmentId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('commitments.id', ondelete='CASCADE'), nullable=True),
            sa.Column('contextId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('contexts.id', ondelete='SET NULL'), nullable=True),
            sa.Column('triggeringMessageId', sa.String(), nullable=True),
            sa.Column('evaluationDecision', sa.String(length=30), nullable=False),
            # 'update' | 'close_terminal' | 'close_with_successor' | 'no_change' |
            # 'new_record' | 'resurrect'
            sa.Column('decisionConfidence', sa.Float(), nullable=True),
            sa.Column('invocationId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('coverageGateFired', sa.Boolean(), nullable=False,
                      server_default=sa.text('false')),
            sa.Column('coverageGateDecision', sa.String(length=20), nullable=True),
            # 'covered' | 'gap'
            sa.Column('coverageGateConfidence', sa.Float(), nullable=True),
            sa.Column('downstreamOutcome', sa.String(length=30), nullable=True),
            # 'true_positive' | 'false_positive' | 'false_negative' | null (pending tag)
            sa.Column('payload', postgresql.JSONB(), nullable=True),
            sa.Column('createdAt', postgresql.TIMESTAMP(timezone=True),
                      nullable=False, server_default=sa.func.now()),
            sa.Index('idx_record_eval_user_created', 'userId', 'createdAt'),
            sa.Index('idx_record_eval_commitment', 'commitmentId'),
            sa.Index('idx_record_eval_message', 'triggeringMessageId'),
            sa.Index('idx_record_eval_coverage', 'coverageGateFired', 'coverageGateDecision'),
        )

    # === commitmenteventtype enum — append new values ===
    with op.get_context().autocommit_block():
        for new_value in _NEW_EVENT_TYPES:
            op.execute(
                f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{new_value}'"
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_table(insp, 'counterparty_record_evaluations'):
        op.drop_table('counterparty_record_evaluations')
    if _has_table(insp, 'cadence_defaults'):
        op.drop_table('cadence_defaults')

    if _has_column(insp, 'person_entities', 'counterpartyKindOverride'):
        op.drop_column('person_entities', 'counterpartyKindOverride')

    for idx in ('idx_context_no_detection', 'idx_context_active_state'):
        if _has_index(insp, 'contexts', idx):
            op.drop_index(idx, table_name='contexts')
    for col in (
        'lastEvaluatedAt', 'softLinkedFromId', 'isNoDetection',
        'activeStateConfidence', 'activeStateChangedAt', 'activeState',
    ):
        if _has_column(insp, 'contexts', col):
            op.drop_column('contexts', col)

    for idx in ('idx_commitment_lineage_chain', 'idx_commitment_relevance_tier'):
        if _has_index(insp, 'commitments', idx):
            op.drop_index(idx, table_name='commitments')
    for col in (
        'failedNudgeCount', 'penaltyScore', 'trajectoryScore',
        'lineageGeneration', 'lineageChainId',
        'decayDayCount', 'engagementResetAt', 'dateSource',
        'triggeringEventId', 'relevanceTier',
    ):
        if _has_column(insp, 'commitments', col):
            op.drop_column('commitments', col)

    # Enum values are not removed on downgrade (Postgres limitation).
