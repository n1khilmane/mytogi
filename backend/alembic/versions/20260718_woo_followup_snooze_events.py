"""WOO follow-up snooze — add follow_up_snoozed / follow_up_snooze_woke event types

Revision ID: b7c8d9e0f1a2
Revises: a6b7c8d9e0f1
Create Date: 2026-07-18
"""
from alembic import op


revision = 'b7c8d9e0f1a2'
down_revision = 'a6b7c8d9e0f1'
branch_labels = None
depends_on = None

_NEW_EVENT_TYPES = ('follow_up_snoozed', 'follow_up_snooze_woke')


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block in older PG;
    # alembic's autocommit_block handles that.
    with op.get_context().autocommit_block():
        for v in _NEW_EVENT_TYPES:
            op.execute(f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{v}'")


def downgrade() -> None:
    # Postgres has no ALTER TYPE ... DROP VALUE; leave the enum values in place.
    pass
