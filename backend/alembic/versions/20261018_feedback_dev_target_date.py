"""Feedback dev triage: SuggestionFeedback.devTargetDate.

`suggestion_feedback.devTargetDate` — the dev's target completion day, entered on the
dashboard when a ticket moves to in_progress (optional; cleared on reopen). Date-only.
devStatus itself stays a plain String; the new in_progress / review values need no
schema change (allowed values live in feedback_helpers.DEV_STATUSES).

Revision ID: b7e4d2f1a9c3
Revises: c4d5e6f7a8b9
Create Date: 2026-10-18

"""
import sqlalchemy as sa

from alembic import op

revision = 'b7e4d2f1a9c3'
down_revision = 'c4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('suggestion_feedback', sa.Column('devTargetDate', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('suggestion_feedback', 'devTargetDate')
