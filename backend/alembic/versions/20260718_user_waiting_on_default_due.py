"""per-user default due date for waiting-ons: users.waitingOnDefaultDueDays

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-07-18
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'c8d9e0f1a2b3'
down_revision = 'b7c8d9e0f1a2'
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
    if not _has_column(insp, 'users', 'waitingOnDefaultDueDays'):
        op.add_column('users', sa.Column('waitingOnDefaultDueDays', sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if _has_column(insp, 'users', 'waitingOnDefaultDueDays'):
        op.drop_column('users', 'waitingOnDefaultDueDays')
