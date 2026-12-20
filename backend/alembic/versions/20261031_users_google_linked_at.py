"""users.googleLinkedAt: explicit "Google was linked" marker (#137 item 2).

Claiming an unlinked password account used to be inferred from `googleRefreshToken IS NULL`,
which is also true after a Google revocation or an undecryptable token. The marker is set when
Google is connected and never cleared.

Backfill: every user with a Google token already linked Google; a user without a password came
in through Google sign-in.

Revision ID: 7a3b9c1d5e2f
Revises: c8d4f0e2a3b5
Create Date: 2026-10-31

"""
import sqlalchemy as sa

from alembic import op

revision = '7a3b9c1d5e2f'
down_revision = 'c8d4f0e2a3b5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('googleLinkedAt', sa.DateTime(timezone=True), nullable=True))
    op.execute(
        'UPDATE users SET "googleLinkedAt" = COALESCE("updatedAt", now()) '
        'WHERE "googleRefreshToken" IS NOT NULL OR "googleAccessToken" IS NOT NULL '
        'OR "passwordHash" IS NULL'
    )


def downgrade() -> None:
    op.drop_column('users', 'googleLinkedAt')
