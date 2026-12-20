"""feedback_area: team-set "where the fix lives" tag on feedback tickets.

suggestion_feedback.area is ui | backend | detection, or NULL (untagged). Manual
tickets already carry UI / Backend in feedbackType, so they are backfilled.

Revision ID: b7e3a1f4c2d8
Revises: 9b2d4f6a8c01
Create Date: 2026-11-11

"""
import sqlalchemy as sa

from alembic import op

revision = 'b7e3a1f4c2d8'
down_revision = '9b2d4f6a8c01'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('suggestion_feedback', sa.Column('area', sa.String(20), nullable=True))
    op.execute("""UPDATE suggestion_feedback SET area = 'ui' WHERE "feedbackType" = 'manual_ui'""")
    op.execute("""UPDATE suggestion_feedback SET area = 'backend' WHERE "feedbackType" = 'manual_backend'""")


def downgrade() -> None:
    op.drop_column('suggestion_feedback', 'area')
