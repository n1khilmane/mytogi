"""UI v4 feedback item 14: Commitment.extraHolders — several people on one waiting-on item.

Additive, nullable JSONB list of {name, email}; the primary holder stays in counterparty*.

Revision ID: c3e4a5b6d7f8
Revises: b2d3f4a5c6e7
Create Date: 2026-10-24

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'c3e4a5b6d7f8'
down_revision = 'b2d3f4a5c6e7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column('commitments', sa.Column('extraHolders', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('commitments', 'extraHolders')
