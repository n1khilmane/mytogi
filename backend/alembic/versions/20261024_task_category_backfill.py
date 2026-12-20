"""UI v4 feedback item 9 (Areas): tasks inherit the architecture classifier's domain as their
area when the user never set one. Going forward the classifier and accept write it; this
backfills rows classified before.

Data-only; not reversible (a user-set category is never touched).

Revision ID: b2d3f4a5c6e7
Revises: a1c2e3b4d5f6
Create Date: 2026-10-24

"""
from alembic import op

revision = 'b2d3f4a5c6e7'
down_revision = 'a1c2e3b4d5f6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        UPDATE tasks t
           SET category = c.domain
          FROM commitments c
         WHERE t."commitmentId" = c.id
           AND t.category IS NULL
           AND c.domain IS NOT NULL
           AND c.domain <> 'Other'
    """)


def downgrade() -> None:
    pass  # data backfill; nothing to restore
