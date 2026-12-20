"""Replace priority enum (low/medium/high) with integer 0-100 on tasks,
ai_suggestions, and execution_telemetry tables.

Revision ID: 004
Revises: 003
Create Date: 2026-03-06

"""
from alembic import op
import sqlalchemy as sa

revision = '004'
down_revision = '003'
branch_labels = None
depends_on = None


def upgrade():
    # ── tasks.priority ─────────────────────────────────────────────────────────
    op.execute("""
        ALTER TABLE tasks
        ALTER COLUMN priority TYPE INTEGER
        USING (
            CASE priority::text
                WHEN 'high'   THEN 80
                WHEN 'medium' THEN 50
                WHEN 'low'    THEN 20
                ELSE 50
            END
        )
    """)
    op.execute('ALTER TABLE tasks ALTER COLUMN priority SET DEFAULT 50')

    # ── ai_suggestions.suggestedPriority ──────────────────────────────────────
    op.execute("""
        ALTER TABLE ai_suggestions
        ALTER COLUMN "suggestedPriority" TYPE INTEGER
        USING (
            CASE "suggestedPriority"::text
                WHEN 'high'   THEN 80
                WHEN 'medium' THEN 50
                WHEN 'low'    THEN 20
                ELSE 50
            END
        )
    """)
    op.execute('ALTER TABLE ai_suggestions ALTER COLUMN "suggestedPriority" SET DEFAULT 50')

    # ── execution_telemetry.priority ──────────────────────────────────────────
    op.execute("""
        ALTER TABLE execution_telemetry
        ALTER COLUMN priority TYPE INTEGER
        USING (
            CASE priority::text
                WHEN 'high'   THEN 80
                WHEN 'medium' THEN 50
                WHEN 'low'    THEN 20
                ELSE NULL
            END
        )
    """)

    # Drop the now-unused priority enum type
    op.execute("DROP TYPE IF EXISTS priority")


def downgrade():
    op.execute("CREATE TYPE priority AS ENUM ('high', 'medium', 'low')")

    op.execute("""
        ALTER TABLE tasks
        ALTER COLUMN priority TYPE priority
        USING (
            CASE
                WHEN priority >= 65 THEN 'high'::priority
                WHEN priority >= 35 THEN 'medium'::priority
                ELSE 'low'::priority
            END
        )
    """)
    op.execute("ALTER TABLE tasks ALTER COLUMN priority DROP DEFAULT")

    op.execute("""
        ALTER TABLE ai_suggestions
        ALTER COLUMN "suggestedPriority" TYPE priority
        USING (
            CASE
                WHEN "suggestedPriority" >= 65 THEN 'high'::priority
                WHEN "suggestedPriority" >= 35 THEN 'medium'::priority
                ELSE 'low'::priority
            END
        )
    """)
    op.execute('ALTER TABLE ai_suggestions ALTER COLUMN "suggestedPriority" DROP DEFAULT')

    op.execute("""
        ALTER TABLE execution_telemetry
        ALTER COLUMN priority TYPE priority
        USING (
            CASE
                WHEN priority >= 65 THEN 'high'::priority
                WHEN priority >= 35 THEN 'medium'::priority
                WHEN priority IS NOT NULL THEN 'low'::priority
                ELSE NULL
            END
        )
    """)
