"""Project Architecture P5: architecture_messages (From/To/Cc per scanned email).

Additive: one new table, written only when ARCHITECTURE_SHADOW_ENABLED.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-10-11

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'f6a7b8c9d0e1'
down_revision = 'e5f6a7b8c9d0'
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        'architecture_messages',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('userId', UUID, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('messageId', sa.String(), nullable=False),
        sa.Column('threadId', sa.String(), nullable=True),
        sa.Column('direction', sa.String(10), nullable=False),
        sa.Column('fromEmail', sa.String(), nullable=True),
        sa.Column('toEmails', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('ccEmails', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('sentAt', TS, nullable=True),
        sa.Column('createdAt', TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('userId', 'messageId', name='uq_arch_message_user_message'),
    )
    op.create_index('idx_arch_message_thread', 'architecture_messages', ['userId', 'threadId'])


def downgrade() -> None:
    op.drop_table('architecture_messages')
