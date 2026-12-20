"""Waiting-on state repair (Oct 24 bug round, ticket 3).

Three inconsistencies left by the hourly escalation job and by counterparty closes that never
touched the linked Task:
  1. commitments with status `escalated` (a status no pipeline reads) go back to the pipeline:
     `pending` when accepted, else `detected`;
  2. open counterparty dependencies whose Task was pulled out of the waiting-on lane
     (`needs_attention` etc.) go back to `pending`;
  3. closed (completed or dismissed) counterparty dependencies whose Task is still open are
     completed the way `close_linked_task` does it (closedByCommitment in flags; prevStatus is
     always `pending` for a dependency, whatever the escalation job did to it).

Data-only; not reversible. Rowcounts are logged. `commitments.status` is a native enum: the
CASE expression is cast explicitly (a bare literal coerces on its own).

Revision ID: d4f5a6b7c8d9
Revises: c3e4a5b6d7f8
Create Date: 2026-10-25

"""
import logging

import sqlalchemy as sa

from alembic import op

revision = 'd4f5a6b7c8d9'
down_revision = 'c3e4a5b6d7f8'
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    escalated = conn.execute(sa.text("""
        UPDATE commitments
           SET status = (CASE WHEN "acceptedAt" IS NOT NULL THEN 'pending' ELSE 'detected' END)::commitmentstatus
         WHERE status = 'escalated'
    """)).rowcount
    back_to_lane = conn.execute(sa.text("""
        UPDATE tasks t
           SET status = 'pending', "agendaOrder" = NULL
          FROM commitments c
         WHERE t."commitmentId" = c.id
           AND c."outputClass" = 'counterparty_commitment'
           AND c.status IN ('detected', 'pending', 'closure_pending_review', 'stale_pending_validation')
           AND t.status NOT IN ('pending', 'completed')
    """)).rowcount
    completed = conn.execute(sa.text("""
        UPDATE tasks t
           SET status = 'completed',
               "completedAt" = COALESCE(c."completedAt", now()),
               flags = (CASE WHEN jsonb_typeof(t.flags) = 'object' THEN t.flags ELSE '{}'::jsonb END)
                       || jsonb_build_object('prevStatus', 'pending', 'closedByCommitment', c.id::text)
          FROM commitments c
         WHERE t."commitmentId" = c.id
           AND c."outputClass" = 'counterparty_commitment'
           AND c.status IN ('completed', 'dismissed')
           AND t.status <> 'completed'
    """)).rowcount
    log.info("woo_state_repair escalated=%s back_to_lane=%s completed=%s", escalated, back_to_lane, completed)


def downgrade() -> None:
    pass  # data repair; nothing to restore
