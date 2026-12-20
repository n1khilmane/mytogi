"""Analytics fields: tasks.originalDueDate, tasks.completedFromStatus, users.dailyCapacityHours.

See docs/specs/analytics/spec.md ("Data and fields").

- originalDueDate: the first due date a task ever had. Earlier dates were never stored, so
  existing tasks are backfilled with their current due date.
- completedFromStatus: the status just before completion, so a done task keeps its lane.
  Backfilled to 'pending' for completed tasks that were closed from the waiting-on lane
  (flags.prevStatus) or are backed by a counterparty commitment; others stay NULL (= mine).
- dailyCapacityHours: per-user capacity for the load chart; NULL = default 6.

Revision ID: a7c3e91d5b20
Revises: b7e3a1f4c2d8
Create Date: 2026-11-07

"""
import sqlalchemy as sa

from alembic import op

revision = 'a7c3e91d5b20'
down_revision = 'b7e3a1f4c2d8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tasks', sa.Column('originalDueDate', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tasks', sa.Column('completedFromStatus', sa.String(length=20), nullable=True))
    op.add_column('users', sa.Column('dailyCapacityHours', sa.Integer(), nullable=True))

    conn = op.get_bind()
    conn.execute(sa.text(
        'UPDATE tasks SET "originalDueDate" = "dueDate" '
        'WHERE "originalDueDate" IS NULL AND "dueDate" IS NOT NULL'
    ))
    conn.execute(sa.text(
        """
        UPDATE tasks t SET "completedFromStatus" = 'pending'
        WHERE t.status = 'completed' AND t."completedFromStatus" IS NULL
          AND (
            t.flags ->> 'prevStatus' = 'pending'
            OR EXISTS (
              SELECT 1 FROM commitments c
              WHERE c.id = t."commitmentId" AND c."outputClass" = 'counterparty_commitment'
            )
          )
        """
    ))


def downgrade() -> None:
    op.drop_column('users', 'dailyCapacityHours')
    op.drop_column('tasks', 'completedFromStatus')
    op.drop_column('tasks', 'originalDueDate')
