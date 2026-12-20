"""Feedback dev-triage: devStatus/devStatusAt/devStatusBy on suggestion_feedback.

Adds the dev-side lifecycle (open | completed | no_action_needed) so the
FeedbackDashboard can hide worked-on rows, plus a partial index for the default
"open" view. Backfills all rows created before 2026-09-10 (the Sep-10 fix round
addressed those clusters): feedbackType=confirm rows — positive signal, nothing
fixable — become no_action_needed; everything else completed.

Revision ID: 9f2a4c6e8b1d
Revises: a2b3c4d5e6f7
Create Date: 2026-09-10

"""
import sqlalchemy as sa

from alembic import op

revision = '9f2a4c6e8b1d'
down_revision = 'a2b3c4d5e6f7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'suggestion_feedback',
        sa.Column('devStatus', sa.String(20), nullable=False, server_default='open'),
    )
    op.add_column(
        'suggestion_feedback',
        sa.Column('devStatusAt', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'suggestion_feedback',
        sa.Column('devStatusBy', sa.String(), nullable=True),
    )
    op.create_index(
        'idx_feedback_dev_status_open',
        'suggestion_feedback',
        ['devStatus'],
        postgresql_where=sa.text("\"devStatus\" = 'open'"),
    )
    # Backfill: pre-Sep-10 backlog was addressed by the Sep-10 fix round.
    op.execute(
        """
        UPDATE suggestion_feedback
        SET "devStatus" = CASE WHEN "feedbackType" = 'confirm'
                               THEN 'no_action_needed' ELSE 'completed' END,
            "devStatusAt" = now(),
            "devStatusBy" = 'backfill'
        WHERE "createdAt" < '2026-09-10'
        """
    )


def downgrade() -> None:
    op.drop_index('idx_feedback_dev_status_open', table_name='suggestion_feedback')
    op.drop_column('suggestion_feedback', 'devStatusBy')
    op.drop_column('suggestion_feedback', 'devStatusAt')
    op.drop_column('suggestion_feedback', 'devStatus')
