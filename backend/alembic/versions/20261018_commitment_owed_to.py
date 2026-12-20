"""UI v4: Commitment.owedToName / owedToEmail — user-set "Owed to" on your own commitments.

Additive, nullable; NULL/NULL = owed to yourself. Independent of the Gate C `ownership`
verdict and of the architecture shadow projection (owedToPersonId).

Revision ID: c4d5e6f7a8b9
Revises: f6a7b8c9d0e1
Create Date: 2026-10-18

"""
import sqlalchemy as sa

from alembic import op

revision = 'c4d5e6f7a8b9'
down_revision = 'f6a7b8c9d0e1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.add_column('commitments', sa.Column('owedToName', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('owedToEmail', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('commitments', 'owedToEmail')
    op.drop_column('commitments', 'owedToName')
