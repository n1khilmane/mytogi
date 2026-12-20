"""Rollout 06 (v14 sidebar + detail panel): Commitment.area, Context.dueDate.

`commitments.area` — the card's Area tile exists on suggested cards, before a Task
(and its `category`) exists; `accept` copies it onto the Task and PATCH writes it
through. `contexts.dueDate` — the "proj. Sep 24" tag on waiting-on cards; only a
manual edit on the dashboard produces it. Both nullable, no backfill.

Revision ID: e5a1c7d93b20
Revises: c3d9e1f2a4b6
Create Date: 2026-10-01

"""
import sqlalchemy as sa

from alembic import op

revision = 'e5a1c7d93b20'
down_revision = 'c3d9e1f2a4b6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('commitments', sa.Column('area', sa.String(length=80), nullable=True))
    op.add_column('contexts', sa.Column('dueDate', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('contexts', 'dueDate')
    op.drop_column('commitments', 'area')
