"""Feedback tracker: short ticket numbers (FB-131) people can quote in Slack or a PR.

Existing rows are numbered in creation order; new rows take the next value.

Revision ID: e1b3c5d7f9a2
Revises: d9a2b3c4e5f6
Create Date: 2026-10-22

"""
import sqlalchemy as sa

from alembic import op

revision = 'e1b3c5d7f9a2'
down_revision = 'd9a2b3c4e5f6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE IF NOT EXISTS feedback_ticket_seq")
    op.add_column('suggestion_feedback', sa.Column('ticketNumber', sa.Integer(), nullable=True))
    op.execute("""
        UPDATE suggestion_feedback f SET "ticketNumber" = n.rn
        FROM (SELECT id, row_number() OVER (ORDER BY "createdAt", id) AS rn FROM suggestion_feedback) n
        WHERE f.id = n.id
    """)
    op.execute("SELECT setval('feedback_ticket_seq', COALESCE((SELECT max(\"ticketNumber\") FROM suggestion_feedback), 0) + 1, false)")
    op.alter_column('suggestion_feedback', 'ticketNumber', nullable=False,
                    server_default=sa.text("nextval('feedback_ticket_seq')"))
    op.create_index('idx_feedback_ticket_number', 'suggestion_feedback', ['ticketNumber'], unique=True)


def downgrade() -> None:
    op.drop_index('idx_feedback_ticket_number', table_name='suggestion_feedback')
    op.drop_column('suggestion_feedback', 'ticketNumber')
    op.execute("DROP SEQUENCE IF EXISTS feedback_ticket_seq")
