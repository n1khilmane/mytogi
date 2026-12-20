"""SEC-11: access_log (who opened whose customer content, when, via which endpoint).

Revision ID: b4e8d2f6a1c3
Revises: a7b3c9d1e2f4
Create Date: 2026-11-01

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'b4e8d2f6a1c3'
down_revision = 'a7b3c9d1e2f4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'access_log',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('actorUserId', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('subjectUserId', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('endpoint', sa.String(120), nullable=False),
        sa.Column('resourceType', sa.String(40), nullable=True),
        sa.Column('resourceId', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_access_log_subject_created', 'access_log', ['subjectUserId', 'createdAt'])
    op.create_index('idx_access_log_actor_created', 'access_log', ['actorUserId', 'createdAt'])


def downgrade() -> None:
    op.drop_index('idx_access_log_actor_created', table_name='access_log')
    op.drop_index('idx_access_log_subject_created', table_name='access_log')
    op.drop_table('access_log')
