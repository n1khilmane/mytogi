"""Allow multiple AI suggestions per email by changing unique constraint from
(userId, sourceId) to (userId, sourceId, title).

This enables the AI to extract and store multiple distinct action items from a
single email instead of being limited to one suggestion per source.

Revision ID: 003
Revises: 002
Create Date: 2026-02-22

"""
from alembic import op

revision = '003'
down_revision = '002'
branch_labels = None
depends_on = None


def upgrade():
    # Drop the old (userId, sourceId) constraint
    op.drop_constraint('uq_suggestion_user_source', 'ai_suggestions', type_='unique')

    # Remove duplicate (userId, sourceId, title) rows before adding the new constraint,
    # keeping the most recently created suggestion for each unique triplet.
    op.execute("""
        DELETE FROM ai_suggestions
        WHERE id NOT IN (
            SELECT DISTINCT ON ("userId", "sourceId", title) id
            FROM ai_suggestions
            WHERE "sourceId" IS NOT NULL
            ORDER BY "userId", "sourceId", title, "createdAt" DESC
        )
        AND "sourceId" IS NOT NULL
    """)

    # Add new constraint that allows multiple suggestions per email (different titles)
    op.create_unique_constraint(
        'uq_suggestion_user_source_title',
        'ai_suggestions',
        ['userId', 'sourceId', 'title']
    )


def downgrade():
    op.drop_constraint('uq_suggestion_user_source_title', 'ai_suggestions', type_='unique')

    # Re-add original constraint (requires removing duplicates first)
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
