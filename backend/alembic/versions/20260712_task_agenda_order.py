"""add agendaOrder to tasks (manual agenda ordering)

Revision ID: e4f5a6b7c8d9
Revises: d3e4f5a6b7c8
Create Date: 2026-07-12
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'e4f5a6b7c8d9'
down_revision = 'd3e4f5a6b7c8'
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

    if not _has_column(insp, 'tasks', 'agendaOrder'):
        op.add_column('tasks', sa.Column('agendaOrder', sa.Integer(), nullable=True))

    if not _has_index(insp, 'tasks', 'idx_task_user_agenda'):
        op.create_index('idx_task_user_agenda', 'tasks', ['userId', 'agendaOrder'])

    # Backfill: seed each user's existing agenda from their current priority order
    # (priority DESC, then newest first) so the flagship dashboard keeps its current
    # ordering instead of dumping every task into the "to order" queue on rollout.
    # Only active root tasks are ordered; completed tasks and subtasks stay NULL.
    op.execute(
        """
        WITH ranked AS (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY "userId"
                       ORDER BY priority DESC, "createdAt" DESC
                   ) AS rn
            FROM tasks
            WHERE "parentId" IS NULL
              AND status <> 'completed'
        )
        UPDATE tasks t
        SET "agendaOrder" = ranked.rn
        FROM ranked
        WHERE t.id = ranked.id
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_index(insp, 'tasks', 'idx_task_user_agenda'):
        op.drop_index('idx_task_user_agenda', table_name='tasks')
    if _has_column(insp, 'tasks', 'agendaOrder'):
        op.drop_column('tasks', 'agendaOrder')
