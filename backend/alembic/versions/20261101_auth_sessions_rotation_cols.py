"""auth_sessions: add prevRefreshTokenHash / rotatedAt if missing.

Those columns were added to c8d4f0e2a3b5 after it was first merged. Prod never ran the earlier
version, but any local/dev DB that did lacks them and every refresh fails. This adds them only
when absent, so it is a no-op on a DB created from the current c8d4f0e2a3b5.

Revision ID: d9e5a1f3b4c6
Revises: 7a3b9c1d5e2f
Create Date: 2026-11-01

"""
from alembic import op

revision = 'd9e5a1f3b4c6'
down_revision = '7a3b9c1d5e2f'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute('ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS "prevRefreshTokenHash" VARCHAR(64)')
    op.execute('ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS "rotatedAt" TIMESTAMP WITH TIME ZONE')
    op.execute(
        'CREATE INDEX IF NOT EXISTS "ix_auth_sessions_prevRefreshTokenHash" '
        'ON auth_sessions ("prevRefreshTokenHash")'
    )


def downgrade() -> None:
    # Columns belong to c8d4f0e2a3b5 on a fresh DB; nothing to undo here.
    pass
