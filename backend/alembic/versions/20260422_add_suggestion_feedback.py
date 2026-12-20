"""add suggestion_feedback table

Revision ID: f1b2c3d4e5a7
Revises: a1b2c3d4e5f6
Create Date: 2026-04-22

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'f1b2c3d4e5a7'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    feedback_type = sa.Enum(
        'dismiss', 'edit', 'false_negative',
        name='feedbacktype',
    )
    feedback_type.create(op.get_bind(), checkfirst=True)

    failure_stage = sa.Enum(
        'kill_filter', 'detection', 'scoring', 'dedup', 'unknown',
        name='failurestage',
    )
    failure_stage.create(op.get_bind(), checkfirst=True)

    op.create_table(
        'suggestion_feedback',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            'feedbackType',
            postgresql.ENUM('dismiss', 'edit', 'false_negative', name='feedbacktype', create_type=False),
            nullable=False,
        ),
        sa.Column('suggestionId', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('emailProcessedId', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('meetingProcessedId', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('reasonCategory', sa.String(), nullable=True),
        sa.Column('reasonText', sa.Text(), nullable=True),
        sa.Column('editDiff', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('originalSuggestion', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            'commitmentType',
            postgresql.ENUM(
                'standard', 'response', 'received', 'dependency', 'closure_event',
                'conditional', 'constraint', 'meeting_prep', 'follow_up_pending',
                name='commitmenttype', create_type=False,
            ),
            nullable=True,
        ),
        sa.Column('flags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            'failureStage',
            postgresql.ENUM(
                'kill_filter', 'detection', 'scoring', 'dedup', 'unknown',
                name='failurestage', create_type=False,
            ),
            nullable=True,
        ),
        sa.Column('createdAt', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['suggestionId'], ['ai_suggestions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['emailProcessedId'], ['emails_processed.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['meetingProcessedId'], ['meetings_processed.id'], ondelete='CASCADE'),
    )

    op.create_index('idx_feedback_user_created', 'suggestion_feedback', ['userId', 'createdAt'], unique=False)
    op.create_index('idx_feedback_type', 'suggestion_feedback', ['feedbackType'], unique=False)
    op.create_index('idx_feedback_failure_stage', 'suggestion_feedback', ['failureStage'], unique=False)
    op.create_index('idx_feedback_commitment_type', 'suggestion_feedback', ['commitmentType'], unique=False)
    op.create_index('idx_feedback_suggestion', 'suggestion_feedback', ['suggestionId'], unique=False)
    op.create_index('idx_feedback_email', 'suggestion_feedback', ['emailProcessedId'], unique=False)


def downgrade() -> None:
    op.drop_index('idx_feedback_email', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_suggestion', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_commitment_type', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_failure_stage', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_type', table_name='suggestion_feedback')
    op.drop_index('idx_feedback_user_created', table_name='suggestion_feedback')
    op.drop_table('suggestion_feedback')

    sa.Enum(name='failurestage').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='feedbacktype').drop(op.get_bind(), checkfirst=True)
