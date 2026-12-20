"""add csv_import to tasksource enum

Revision ID: a1b2c3d4e5f6
Revises: 007_suggestion_expiry
Create Date: 2026-04-19

"""
from alembic import op


revision = 'a1b2c3d4e5f6'
down_revision = '007_suggestion_expiry'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ALTER TYPE ... ADD VALUE cannot run inside a transaction block.
    # Alembic opens one by default, so commit first and run autocommit.
    connection = op.get_bind()
    connection.execute(sa_text_wrap("COMMIT"))
    connection.execute(sa_text_wrap("ALTER TYPE tasksource ADD VALUE IF NOT EXISTS 'csv_import'"))


def downgrade() -> None:
    # Postgres does not support removing enum values without recreating the type.
    # Left as a no-op; the value is inert until code uses it.
    pass


def sa_text_wrap(sql: str):
    import sqlalchemy as sa
    return sa.text(sql)
