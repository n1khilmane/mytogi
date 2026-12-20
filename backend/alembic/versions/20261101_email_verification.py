"""Email verification (SEC-10): users.emailVerifiedAt + email_verification_tokens.

Every existing user counts as verified (backfill), so turning on REQUIRE_EMAIL_VERIFICATION
never locks out an account that exists today.

Revision ID: 3c8e5a7b1d90
Revises: b4e8d2f6a1c3
Create Date: 2026-11-01

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = '3c8e5a7b1d90'
down_revision = 'b4e8d2f6a1c3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('emailVerifiedAt', sa.DateTime(timezone=True), nullable=True))
    op.execute('UPDATE users SET "emailVerifiedAt" = now()')
    op.create_table(
        'email_verification_tokens',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('tokenHash', sa.String(64), nullable=False),
        sa.Column('expiresAt', sa.DateTime(timezone=True), nullable=False),
        sa.Column('usedAt', sa.DateTime(timezone=True), nullable=True),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_email_verification_tokens_userId', 'email_verification_tokens', ['userId'])
    op.create_unique_constraint('uq_email_verification_tokens_tokenHash', 'email_verification_tokens', ['tokenHash'])


def downgrade() -> None:
    op.drop_table('email_verification_tokens')
    op.drop_column('users', 'emailVerifiedAt')
