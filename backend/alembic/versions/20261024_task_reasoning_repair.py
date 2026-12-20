"""UI v4 feedback item 2: restore the detection rationale on tasks whose `contextReasoning`
was overwritten by the hourly escalation job ("Task requires immediate attention: ...").

Data-only. Rows linked to a commitment get back what accept writes
(`detectionReasoning`, else `sourceText`); the rest are cleared. Not reversible.

Revision ID: a1c2e3b4d5f6
Revises: e1b3c5d7f9a2
Create Date: 2026-10-24

"""
import logging

import sqlalchemy as sa

from alembic import op

revision = 'a1c2e3b4d5f6'
down_revision = 'e1b3c5d7f9a2'
branch_labels = None
depends_on = None

PREFIX = "Task requires immediate attention:%"
log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    repaired = conn.execute(sa.text(f"""
        UPDATE tasks t
           SET "contextReasoning" = COALESCE(c."detectionReasoning", c."sourceText")
          FROM commitments c
         WHERE t."commitmentId" = c.id
           AND t."contextReasoning" LIKE '{PREFIX}'
           AND COALESCE(c."detectionReasoning", c."sourceText") IS NOT NULL
    """)).rowcount
    cleared = conn.execute(sa.text(f"""UPDATE tasks SET "contextReasoning" = NULL WHERE "contextReasoning" LIKE '{PREFIX}'""")).rowcount
    log.info("task_reasoning_repair repaired=%s cleared=%s", repaired, cleared)


def downgrade() -> None:
    pass  # data repair; nothing to restore
