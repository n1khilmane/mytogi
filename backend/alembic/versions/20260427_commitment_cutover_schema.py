"""commitment cutover schema — UI-parity columns + feedback pipeline flag

Adds:
- commitments: title, estimatedMinutes, sourceRef, sourceThreadId, sourceSender, dealId,
  acceptedAt, dismissedAt, expiredAt, expiryReason + 3 indexes
- tasks: commitmentId (+ index)
- execution_telemetry: commitmentId
- suggestion_feedback: pipeline (NOT NULL default 'commitment_v1') + commitmentId FK
  + idx_feedback_pipeline_created + idx_feedback_commitment

Backfills suggestion_feedback rows that have a suggestionId set with pipeline='legacy_aisuggestion'.

Revision ID: c0a1b2c3d4e5
Revises: f1b2c3d4e5a7
Create Date: 2026-04-27

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'c0a1b2c3d4e5'
down_revision = 'f1b2c3d4e5a7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # === commitments: UI-parity columns ===
    op.add_column('commitments', sa.Column('title', sa.String(length=200), nullable=True))
    op.add_column('commitments', sa.Column('estimatedMinutes', sa.Integer(), nullable=True))
    op.add_column('commitments', sa.Column('sourceRef', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('sourceThreadId', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('sourceSender', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('dealId', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('acceptedAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('commitments', sa.Column('dismissedAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('commitments', sa.Column('expiredAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    op.add_column('commitments', sa.Column('expiryReason', sa.String(length=40), nullable=True))

    op.create_index('idx_commitment_legacy_suggestion', 'commitments', ['legacySuggestionId'], unique=False)
    op.create_index('idx_commitment_source_thread', 'commitments', ['sourceThreadId'], unique=False)
    op.create_index(
        'idx_commitment_lifecycle',
        'commitments',
        ['userId', 'status', 'expiredAt', 'dismissedAt', 'acceptedAt'],
        unique=False,
    )

    # === tasks: traceability back to commitment ===
    op.add_column('tasks', sa.Column('commitmentId', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_index('idx_task_commitment', 'tasks', ['commitmentId'], unique=False)

    # === execution_telemetry: continuity for new accept flow ===
    op.add_column('execution_telemetry', sa.Column('commitmentId', postgresql.UUID(as_uuid=True), nullable=True))

    # === suggestion_feedback: pipeline flag + commitmentId target ===
    # Add pipeline NOT NULL with server default so existing rows get a value automatically.
    op.add_column(
        'suggestion_feedback',
        sa.Column('pipeline', sa.String(length=40), nullable=False, server_default=sa.text("'commitment_v1'")),
    )
    op.add_column('suggestion_feedback', sa.Column('commitmentId', postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        'fk_suggestion_feedback_commitment',
        'suggestion_feedback', 'commitments',
        ['commitmentId'], ['id'],
        ondelete='SET NULL',
    )
    op.create_index('idx_feedback_pipeline_created', 'suggestion_feedback', ['pipeline', 'createdAt'], unique=False)
    op.create_index('idx_feedback_commitment', 'suggestion_feedback', ['commitmentId'], unique=False)

    # === Backfill: flag historical AISuggestion-origin feedback rows ===
    op.execute(
        "UPDATE suggestion_feedback SET pipeline = 'legacy_aisuggestion' WHERE \"suggestionId\" IS NOT NULL"
    )


def downgrade() -> None:
    # === suggestion_feedback ===
    op.drop_index('idx_feedback_commitment', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_pipeline_created', table_name='suggestion_feedback')
    op.drop_constraint('fk_suggestion_feedback_commitment', 'suggestion_feedback', type_='foreignkey')
    op.drop_column('suggestion_feedback', 'commitmentId')
    op.drop_column('suggestion_feedback', 'pipeline')

    # === execution_telemetry ===
    op.drop_column('execution_telemetry', 'commitmentId')

    # === tasks ===
    op.drop_index('idx_task_commitment', table_name='tasks')
    op.drop_column('tasks', 'commitmentId')

    # === commitments ===
    op.drop_index('idx_commitment_lifecycle', table_name='commitments')
    op.drop_index('idx_commitment_source_thread', table_name='commitments')
    op.drop_index('idx_commitment_legacy_suggestion', table_name='commitments')
    op.drop_column('commitments', 'expiryReason')
    op.drop_column('commitments', 'expiredAt')
    op.drop_column('commitments', 'dismissedAt')
    op.drop_column('commitments', 'acceptedAt')
    op.drop_column('commitments', 'dealId')
    op.drop_column('commitments', 'sourceSender')
    op.drop_column('commitments', 'sourceThreadId')
    op.drop_column('commitments', 'sourceRef')
    op.drop_column('commitments', 'estimatedMinutes')
    op.drop_column('commitments', 'title')
