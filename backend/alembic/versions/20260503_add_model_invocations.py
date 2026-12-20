"""add model_invocations table

Captures rendered prompt + raw response for every commitment-detection and
priority-scoring Gemini call. Joined to suggestion_feedback (via commitmentId or
emailProcessedId) to build (input, output, correction) tuples for fine-tuning,
and supports manual replay against alternate Gemini models via parentInvocationId.

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-05-03

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'e2f3a4b5c6d7'
down_revision = 'd1e2f3a4b5c6'
branch_labels = None
depends_on = None


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'model_invocations' not in insp.get_table_names():
        op.create_table(
            'model_invocations',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                'userId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('users.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('callSite', sa.String(length=40), nullable=False),
            sa.Column('promptVersion', sa.String(length=40), nullable=False),
            sa.Column('promptText', sa.Text(), nullable=False),
            sa.Column('responseText', sa.Text(), nullable=True),
            sa.Column(
                'emailProcessedId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('emails_processed.id', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column(
                'meetingProcessedId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('meetings_processed.id', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column(
                'commitmentId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('commitments.id', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column('success', sa.Boolean(), nullable=False, server_default=sa.text('true')),
            sa.Column('errorMessage', sa.Text(), nullable=True),
            sa.Column('modelName', sa.String(length=80), nullable=True),
            sa.Column('latencyMs', sa.Integer(), nullable=True),
            sa.Column('promptTokens', sa.Integer(), nullable=True),
            sa.Column('responseTokens', sa.Integer(), nullable=True),
            sa.Column(
                'runType',
                sa.String(length=20),
                nullable=False,
                server_default='production',
            ),
            sa.Column(
                'parentInvocationId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('model_invocations.id', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column(
                'triggeredByUserId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('users.id', ondelete='SET NULL'),
                nullable=True,
            ),
            sa.Column(
                'createdAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )

    insp = inspect(bind)
    if 'model_invocations' in insp.get_table_names():
        for idx_name, cols in (
            ('idx_mi_user_created', ['userId', 'createdAt']),
            ('idx_mi_callsite_version', ['callSite', 'promptVersion', 'createdAt']),
            ('idx_mi_commitment', ['commitmentId']),
            ('idx_mi_email_processed', ['emailProcessedId']),
            ('idx_mi_meeting_processed', ['meetingProcessedId']),
            ('idx_mi_parent', ['parentInvocationId']),
        ):
            if not _has_index(insp, 'model_invocations', idx_name):
                op.create_index(idx_name, 'model_invocations', cols)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'model_invocations' in insp.get_table_names():
        for idx in (
            'idx_mi_parent',
            'idx_mi_meeting_processed',
            'idx_mi_email_processed',
            'idx_mi_commitment',
            'idx_mi_callsite_version',
            'idx_mi_user_created',
        ):
            if _has_index(insp, 'model_invocations', idx):
                op.drop_index(idx, table_name='model_invocations')
        op.drop_table('model_invocations')
