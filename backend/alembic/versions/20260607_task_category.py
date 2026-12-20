"""add category to tasks

Revision ID: c2d3e4f5a6b7
Revises: b1c2d3e4f5a6
Create Date: 2026-06-07
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'c2d3e4f5a6b7'
down_revision = 'b1c2d3e4f5a6'
branch_labels = None
depends_on = None


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def _has_index(insp, table: str, index: str) -> bool:
    try:
        return any(i['name'] == index for i in insp.get_indexes(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if not _has_column(insp, 'tasks', 'category'):
        op.add_column('tasks', sa.Column('category', sa.String(length=80), nullable=True))
    if not _has_index(insp, 'tasks', 'idx_task_category'):
        op.create_index('idx_task_category', 'tasks', ['userId', 'category'])


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_index(insp, 'tasks', 'idx_task_category'):
        op.drop_index('idx_task_category', table_name='tasks')
    if _has_column(insp, 'tasks', 'category'):
        op.drop_column('tasks', 'category')
