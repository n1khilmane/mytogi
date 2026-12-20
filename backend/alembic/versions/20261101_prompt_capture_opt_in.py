"""SEC-6: per-user prompt-capture opt-in; model_invocations.promptText nullable.

`users.promptCaptureOptIn` gates storing prompt/response text. Every existing user is an
internal feedback user (decision 002), so they are switched ON here to keep replay
working; new users default to OFF. `promptText` becomes nullable because the retention
purge (`purge_expired_content`) nulls it after the window and non-opted-in users never
store it.

Revision ID: a7b3c9d1e2f4
Revises: d9e5a1f3b4c6
Create Date: 2026-11-01

"""
import sqlalchemy as sa

from alembic import op

revision = 'a7b3c9d1e2f4'
down_revision = 'd9e5a1f3b4c6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'users',
        sa.Column('promptCaptureOptIn', sa.Boolean(), nullable=False, server_default='false'),
    )
    # Existing users are all internal: keep their capture on.
    op.execute('UPDATE users SET "promptCaptureOptIn" = true')
    op.alter_column('model_invocations', 'promptText', existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    # Purged rows have no prompt; restore NOT NULL with an empty string for them.
    op.execute("UPDATE model_invocations SET \"promptText\" = '' WHERE \"promptText\" IS NULL")
    op.alter_column('model_invocations', 'promptText', existing_type=sa.Text(), nullable=False)
    op.drop_column('users', 'promptCaptureOptIn')
