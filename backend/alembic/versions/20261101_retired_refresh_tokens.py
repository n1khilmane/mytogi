"""retired_refresh_tokens: refresh-token reuse detection (SEC-18).

One row per rotated-out refresh token (SHA-256 only). A replay of one, outside the 30s
grace window, revokes the session it belonged to. Rows go with their session (cascade).

Revision ID: 9b2d4f6a8c01
Revises: 3c8e5a7b1d90
Create Date: 2026-11-01

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '9b2d4f6a8c01'
down_revision = '3c8e5a7b1d90'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'retired_refresh_tokens',
        sa.Column('tokenHash', sa.String(64), primary_key=True),
        sa.Column('sessionId', postgresql.UUID(as_uuid=True), sa.ForeignKey('auth_sessions.id', ondelete='CASCADE'), nullable=False),
        sa.Column('retiredAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_retired_refresh_tokens_sessionId', 'retired_refresh_tokens', ['sessionId'])


def downgrade() -> None:
    op.drop_table('retired_refresh_tokens')
