"""context auto-created flag — column for distinguishing auto-spawned contexts

Adds Context.autoCreated (BOOLEAN, default false) so the dashboard can render
an "auto-created — rename?" affordance on contexts created by the counterparty
pipeline when no HubSpot deal linkage existed.

Revision ID: f9a6c4e3d2b1
Revises: e8f5b3d2c1a0
Create Date: 2026-05-30
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'f9a6c4e3d2b1'
down_revision = 'e8f5b3d2c1a0'
branch_labels = None
depends_on = None


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if not _has_column(insp, 'contexts', 'autoCreated'):
        op.add_column(
            'contexts',
            sa.Column(
                'autoCreated',
                sa.Boolean(),
                nullable=False,
                server_default=sa.text('false'),
            ),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    if _has_column(insp, 'contexts', 'autoCreated'):
        op.drop_column('contexts', 'autoCreated')
