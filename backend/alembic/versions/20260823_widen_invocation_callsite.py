"""Widen model_invocations.callSite varchar(40) -> varchar(80).

"counterparty_evaluator.responsibility_gate" is 42 characters — every
responsibility-gate invocation row failed to insert (StringDataRightTruncation,
swallowed by invocation_capture's warning handler) since the WOO gate shipped.

Revision ID: a2b3c4d5e6f7
Revises: f1a2b3c4d5e6
Create Date: 2026-08-23

"""
import sqlalchemy as sa
from alembic import op

revision = 'a2b3c4d5e6f7'
down_revision = 'f1a2b3c4d5e6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column('model_invocations', 'callSite', existing_type=sa.String(40),
                    type_=sa.String(80), existing_nullable=False)


def downgrade() -> None:
    # Truncate any values longer than 40 before narrowing back.
    op.execute('UPDATE model_invocations SET "callSite" = left("callSite", 40) WHERE length("callSite") > 40')
    op.alter_column('model_invocations', 'callSite', existing_type=sa.String(80),
                    type_=sa.String(40), existing_nullable=False)
