"""Feedback tracker v2: seven statuses + ticket fields (docs/specs/feedback-tracker/).

Statuses (plain String, values in feedback_helpers.DEV_STATUSES):
    open -> new, review -> verifying, completed -> done, no_action_needed -> archived;
    in_progress unchanged; discuss and long_term are new (no rows yet).
Today's `review` rows are built fixes waiting for a founder check, hence verifying.

New columns on suggestion_feedback (all nullable or defaulted, so writers keep working):
    title, body              manual tickets (system rows derive a display title)
    intakeChannel            web_app | canny_import | NULL (system rows: derived from pipeline)
    priority                 low | med | high, default med
    assigneeId               FK users, SET NULL
    devStartDate             first move to in_progress
    completedAt              move to done / archived
    resolutionNote           required to enter done / archived
    verifyStep               internal | founders | beta | everyone (while verifying)
    groupId                  self-FK: a case -> the ticket it was grouped into (NULL = ticket)
    userFlagged              edits only: user said "Togi should have known this"
    reviewOn / reviewTrigger / reviewAfterId   Long Term review date, trigger text, blocking ticket

Existing edit rows get userFlagged=true so nothing already on the board disappears;
only new edits need the flag. FeedbackType gains manual_ui and manual_backend.

Revision ID: c8f1e2a3b4d5
Revises: b7e4d2f1a9c3
Create Date: 2026-10-21

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'c8f1e2a3b4d5'
down_revision = 'b7e4d2f1a9c3'
branch_labels = None
depends_on = None

_REMAP = {"open": "new", "review": "verifying", "completed": "done", "no_action_needed": "archived"}


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for v in ("manual_ui", "manual_backend"):
            op.execute(f"ALTER TYPE feedbacktype ADD VALUE IF NOT EXISTS '{v}'")

    t = 'suggestion_feedback'
    op.add_column(t, sa.Column('title', sa.String(200), nullable=True))
    op.add_column(t, sa.Column('body', sa.Text(), nullable=True))
    op.add_column(t, sa.Column('intakeChannel', sa.String(30), nullable=True))
    op.add_column(t, sa.Column('priority', sa.String(10), nullable=False, server_default='med'))
    op.add_column(t, sa.Column('assigneeId', postgresql.UUID(as_uuid=True),
                               sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True))
    op.add_column(t, sa.Column('devStartDate', sa.Date(), nullable=True))
    op.add_column(t, sa.Column('completedAt', sa.DateTime(timezone=True), nullable=True))
    op.add_column(t, sa.Column('resolutionNote', sa.Text(), nullable=True))
    op.add_column(t, sa.Column('verifyStep', sa.String(20), nullable=True))
    op.add_column(t, sa.Column('groupId', postgresql.UUID(as_uuid=True),
                               sa.ForeignKey('suggestion_feedback.id', ondelete='SET NULL'), nullable=True))
    op.add_column(t, sa.Column('userFlagged', sa.Boolean(), nullable=True))
    op.add_column(t, sa.Column('reviewOn', sa.Date(), nullable=True))
    op.add_column(t, sa.Column('reviewTrigger', sa.Text(), nullable=True))
    op.add_column(t, sa.Column('reviewAfterId', postgresql.UUID(as_uuid=True),
                               sa.ForeignKey('suggestion_feedback.id', ondelete='SET NULL'), nullable=True))
    op.create_index('idx_feedback_group', t, ['groupId'])
    op.create_index('idx_feedback_assignee', t, ['assigneeId'])

    for old, new in _REMAP.items():
        op.execute(f"UPDATE suggestion_feedback SET \"devStatus\" = '{new}' WHERE \"devStatus\" = '{old}'")
    op.alter_column(t, 'devStatus', server_default='new')
    op.execute("DROP INDEX IF EXISTS idx_feedback_dev_status_open")
    op.create_index('idx_feedback_dev_status_new', t, ['createdAt'],
                    postgresql_where=sa.text("\"devStatus\" = 'new'"))

    op.execute("""UPDATE suggestion_feedback SET "completedAt" = COALESCE("devStatusAt", "createdAt")
                  WHERE "devStatus" IN ('done', 'archived')""")
    op.execute("""UPDATE suggestion_feedback SET "devStartDate" = ("devStatusAt" AT TIME ZONE 'UTC')::date
                  WHERE "devStatus" = 'in_progress' AND "devStatusAt" IS NOT NULL""")
    op.execute("""UPDATE suggestion_feedback SET "resolutionNote" = 'Known no-fix case. Archived automatically.'
                  WHERE "devStatus" = 'archived' AND "devStatusBy" = 'auto'""")
    op.execute("UPDATE suggestion_feedback SET \"userFlagged\" = true WHERE \"feedbackType\" = 'edit'")


def downgrade() -> None:
    t = 'suggestion_feedback'
    op.execute("UPDATE suggestion_feedback SET \"devStatus\" = 'open' WHERE \"devStatus\" IN ('discuss', 'long_term')")
    for old, new in _REMAP.items():
        op.execute(f"UPDATE suggestion_feedback SET \"devStatus\" = '{old}' WHERE \"devStatus\" = '{new}'")
    op.drop_index('idx_feedback_dev_status_new', table_name=t)
    op.create_index('idx_feedback_dev_status_open', t, ['devStatus'],
                    postgresql_where=sa.text("\"devStatus\" = 'open'"))
    op.alter_column(t, 'devStatus', server_default='open')
    op.drop_index('idx_feedback_assignee', table_name=t)
    op.drop_index('idx_feedback_group', table_name=t)
    for col in ('reviewAfterId', 'reviewTrigger', 'reviewOn', 'userFlagged', 'groupId', 'verifyStep', 'resolutionNote', 'completedAt',
                'devStartDate', 'assigneeId', 'priority', 'intakeChannel', 'body', 'title'):
        op.drop_column(t, col)
    # Enum values stay: Postgres can't drop one cleanly (same as earlier migrations).
