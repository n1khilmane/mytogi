"""Follow-up drafts whose lead dependency is no longer current are superseded (Oct 24 bug
round, ticket 4: "Draft ready" cards for closed items). Same rule as `reconcile_draft` and the
read sites after this round (the lead must be current; a holding-status lead counts as not
current), same transition (status superseded, reason dependency_closed), without the
per-draft event row.

Data-only; not reversible. Rowcount logged.

Revision ID: e5a6b7c8d9f0
Revises: d4f5a6b7c8d9
Create Date: 2026-10-25

"""
import logging

import sqlalchemy as sa

from alembic import op

revision = 'e5a6b7c8d9f0'
down_revision = 'd4f5a6b7c8d9'
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("SET LOCAL lock_timeout = '5s'"))
    n = conn.execute(sa.text("""
        UPDATE followup_drafts d
           SET status = 'superseded', "supersededReason" = 'dependency_closed'
          FROM commitments c
         WHERE c.id = d."leadCommitmentId"
           AND d.status IN ('ready', 'awaiting_mark_sent')
           AND c.status NOT IN ('detected', 'pending')
    """)).rowcount
    log.info("followup_draft_repair superseded=%s", n)


def downgrade() -> None:
    pass  # data repair; nothing to restore
