"""auth_sessions: revocable sign-in sessions (security audit: no logout / revocation).

Access JWTs now carry `sid` and expire in minutes; this table holds the session each one
names, plus the SHA-256 of its refresh token. Revoking a row signs that device out.

Revision ID: c8d4f0e2a3b5
Revises: 5ec1a7e00a01
Create Date: 2026-10-30

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'c8d4f0e2a3b5'
down_revision = '5ec1a7e00a01'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'auth_sessions',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('client', sa.String(16), nullable=False),
        sa.Column('refreshTokenHash', sa.String(64), nullable=False),
        sa.Column('prevRefreshTokenHash', sa.String(64), nullable=True),
        sa.Column('rotatedAt', sa.DateTime(timezone=True), nullable=True),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('lastUsedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('expiresAt', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revokedAt', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_auth_sessions_userId', 'auth_sessions', ['userId'])
    op.create_index('ix_auth_sessions_prevRefreshTokenHash', 'auth_sessions', ['prevRefreshTokenHash'])
    op.create_unique_constraint('uq_auth_sessions_refreshTokenHash', 'auth_sessions', ['refreshTokenHash'])


def downgrade() -> None:
    op.drop_table('auth_sessions')
