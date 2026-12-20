"""add reminderDate to tasks

Revision ID: 8afc48f37d7f
Revises: 004
Create Date: 2026-03-22 19:56:46.019190

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '8afc48f37d7f'
down_revision = '004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tasks', sa.Column('reminderDate', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('tasks', 'reminderDate')
