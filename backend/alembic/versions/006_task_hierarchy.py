"""Add parent_id and child_position to tasks for hierarchical nesting.

Revision ID: 006_task_hierarchy
Revises: 027fcb304772
Create Date: 2026-04-16

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '006_task_hierarchy'
down_revision = '005_commitment_arch'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('tasks', sa.Column('parentId', postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column('tasks', sa.Column('childPosition', sa.Integer(), nullable=False, server_default='0'))
    op.create_foreign_key('fk_task_parent', 'tasks', 'tasks', ['parentId'], ['id'], ondelete='SET NULL')
    op.create_index('idx_task_parent_id', 'tasks', ['userId', 'parentId'])


def downgrade() -> None:
    op.drop_index('idx_task_parent_id', table_name='tasks')
    op.drop_constraint('fk_task_parent', 'tasks', type_='foreignkey')
    op.drop_column('tasks', 'childPosition')
    op.drop_column('tasks', 'parentId')
