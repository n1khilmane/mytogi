"""add user_org_charts table

Per-user uploaded organisational chart. Used by detection's Gate 2 to
distinguish addressed colleagues from the user themselves, suppressing
the "not_mine" false-positive class observed in production feedback.

Revision ID: b4f2d3e5c6a7
Revises: a3e1c2d4b5f6
Create Date: 2026-05-22
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'b4f2d3e5c6a7'
down_revision = 'a3e1c2d4b5f6'
branch_labels = None
depends_on = None


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'user_org_charts' not in insp.get_table_names():
        op.create_table(
            'user_org_charts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                'userId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('users.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('sourceFormat', sa.String(length=10), nullable=False),
            sa.Column('sourceFilename', sa.String(length=255), nullable=True),
            sa.Column('sourceContent', sa.Text(), nullable=True),
            sa.Column('members', postgresql.JSONB(), nullable=False),
            sa.Column('memberCount', sa.Integer(), nullable=False, server_default='0'),
            sa.Column(
                'parsedAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                'createdAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                'updatedAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.UniqueConstraint('userId', name='uq_user_org_chart_user'),
        )
        op.create_index(
            'idx_user_org_chart_user',
            'user_org_charts',
            ['userId'],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'user_org_charts' in insp.get_table_names():
        if _has_index(insp, 'user_org_charts', 'idx_user_org_chart_user'):
            op.drop_index('idx_user_org_chart_user', table_name='user_org_charts')
        op.drop_table('user_org_charts')
