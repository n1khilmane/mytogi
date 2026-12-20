"""Per-card ownership: Commitment.ownership JSONB.

The project/owner verdict Gate C decided for THIS email, stored on the card instead of
being looked up from the per-counterparty cache slot at read time (Sep 2026: a card on
the ">160 channels" thread showed the "Conference Selection Workflow" slot written from
another thread). No backfill: rows created before this migration read "Not assessed".

Revision ID: c3d9e1f2a4b6
Revises: 9f2a4c6e8b1d
Create Date: 2026-09-18

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'c3d9e1f2a4b6'
down_revision = '9f2a4c6e8b1d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('commitments', sa.Column('ownership', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('commitments', 'ownership')
