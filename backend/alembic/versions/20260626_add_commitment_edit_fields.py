"""add notes, link, reminderDate to commitments (inline-edit parity)

Revision ID: d3e4f5a6b7c8
Revises: c2d3e4f5a6b7
Create Date: 2026-06-26
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'd3e4f5a6b7c8'
down_revision = 'c2d3e4f5a6b7'
branch_labels = None
depends_on = None


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # Guarded: db_init.py runs create_all() before `alembic upgrade head`, so a
    # fresh DB already has these columns from the model — only add when missing.
    if not _has_column(insp, 'commitments', 'notes'):
        op.add_column('commitments', sa.Column('notes', sa.Text(), nullable=True))
    if not _has_column(insp, 'commitments', 'link'):
        op.add_column('commitments', sa.Column('link', sa.String(length=2048), nullable=True))
    if not _has_column(insp, 'commitments', 'reminderDate'):
        op.add_column('commitments', sa.Column('reminderDate', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_column(insp, 'commitments', 'reminderDate'):
        op.drop_column('commitments', 'reminderDate')
    if _has_column(insp, 'commitments', 'link'):
        op.drop_column('commitments', 'link')
    if _has_column(insp, 'commitments', 'notes'):
        op.drop_column('commitments', 'notes')
