"""DB cleanup (rollout 03): drop the dead signal_logs table.

Zero readers/writers anywhere — its writer (PriorityEngine) was never called
from any route/service/job. Historical rows (243 on dev) are preserved in the
master snapshot. The signalsourcetype and prioritylevel enum types stay:
Commitment.sourceType and ai_suggestions.priorityLevel still use them.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-08-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = 'e0f1a2b3c4d5'
down_revision = 'd9e0f1a2b3c4'
branch_labels = None
depends_on = None


def _table_exists(table: str) -> bool:
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_name = :table"
    ), {"table": table})
    return result.fetchone() is not None


def upgrade() -> None:
    if _table_exists('signal_logs'):
        op.drop_table('signal_logs')


def downgrade() -> None:
    if not _table_exists('signal_logs'):
        op.create_table(
            'signal_logs',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('dealContextId', postgresql.UUID(as_uuid=True), sa.ForeignKey('deal_contexts.id', ondelete='CASCADE'), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('sourceType', postgresql.ENUM('email', 'meeting', 'hubspot', 'manual', name='signalsourcetype', create_type=False), nullable=False),
            sa.Column('sourceId', sa.String(), nullable=False),
            sa.Column('signals', postgresql.JSONB(), nullable=False),
            sa.Column('urgencyScore', sa.Integer(), nullable=True),
            sa.Column('importanceScore', sa.Integer(), nullable=True),
            sa.Column('computedPriority', postgresql.ENUM('P0', 'P1', 'P2', 'P3', 'P4', name='prioritylevel', create_type=False), nullable=True),
            sa.Column('snapshotVersionBefore', sa.Integer(), nullable=True),
            sa.Column('snapshotDelta', postgresql.JSONB(), nullable=True),
            sa.Column('tasksCreated', postgresql.JSONB(), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index('idx_signal_log_user', 'signal_logs', ['userId'])
        op.create_index('idx_signal_log_deal', 'signal_logs', ['dealId'])
        op.create_index('idx_signal_log_source', 'signal_logs', ['sourceType', 'sourceId'])
        op.create_index('idx_signal_log_created', 'signal_logs', ['createdAt'])
