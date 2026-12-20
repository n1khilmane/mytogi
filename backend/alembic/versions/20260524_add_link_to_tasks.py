"""add link and linkLabel to tasks

Revision ID: c5a3b1d8e7f4
Revises: b4f2d3e5c6a7
Create Date: 2026-05-24
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'c5a3b1d8e7f4'
down_revision = 'b4f2d3e5c6a7'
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

    if not _has_column(insp, 'tasks', 'link'):
        op.add_column('tasks', sa.Column('link', sa.String(length=2048), nullable=True))
    if not _has_column(insp, 'tasks', 'linkLabel'):
        op.add_column('tasks', sa.Column('linkLabel', sa.String(length=120), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_column(insp, 'tasks', 'linkLabel'):
        op.drop_column('tasks', 'linkLabel')
    if _has_column(insp, 'tasks', 'link'):
        op.drop_column('tasks', 'link')
