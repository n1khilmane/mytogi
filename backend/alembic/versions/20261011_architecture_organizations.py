"""Project Architecture P3: organizations table + users.organizationId.

Additive: a new table and one nullable column; no backfill (users join an org lazily
through the shadow people sync, which is off by default).

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-10-11

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'e5f6a7b8c9d0'
down_revision = 'd4e5f6a7b8c9'
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")  # fail fast rather than queue behind live traffic on users
    op.create_table(
        'organizations',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('domains', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('internalEmails', postgresql.JSONB(), nullable=False, server_default='[]'),
        sa.Column('settings', postgresql.JSONB(), nullable=True),
        sa.Column('createdAt', TS, nullable=False, server_default=sa.func.now()),
        sa.Column('updatedAt', TS, nullable=False, server_default=sa.func.now()),
    )
    op.add_column('users', sa.Column('organizationId', UUID, nullable=True))
    op.create_foreign_key(
        'fk_users_organizationId', 'users', 'organizations', ['organizationId'], ['id'], ondelete='SET NULL',
    )
    op.create_index('ix_users_organizationId', 'users', ['organizationId'])


def downgrade() -> None:
    op.drop_index('ix_users_organizationId', table_name='users')
    op.drop_constraint('fk_users_organizationId', 'users', type_='foreignkey')
    op.drop_column('users', 'organizationId')
    op.drop_table('organizations')
