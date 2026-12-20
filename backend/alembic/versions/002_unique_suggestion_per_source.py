"""Add unique constraint on AISuggestion (userId, sourceId) to prevent duplicate suggestions from the same email.

Revision ID: 002
Revises: 001_deal_intelligence
Create Date: 2026-02-19

"""
from alembic import op

revision = '002'
down_revision = '001_deal_intelligence'
branch_labels = None
depends_on = None


def upgrade():
    # Remove any existing duplicates before adding the constraint.
    # Keep the earliest suggestion (lowest createdAt) for each (userId, sourceId) pair.
    op.execute("""
        DELETE FROM ai_suggestions
        WHERE id NOT IN (
            SELECT DISTINCT ON ("userId", "sourceId") id
            FROM ai_suggestions
            WHERE "sourceId" IS NOT NULL
            ORDER BY "userId", "sourceId", "createdAt" ASC
        )
        AND "sourceId" IS NOT NULL
    """)

    op.create_unique_constraint(
        'uq_suggestion_user_source',
        'ai_suggestions',
        ['userId', 'sourceId']
    )


def downgrade():
    op.drop_constraint('uq_suggestion_user_source', 'ai_suggestions', type_='unique')
