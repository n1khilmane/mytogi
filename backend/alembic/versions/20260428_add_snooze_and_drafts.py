"""add snoozed_until to commitments + drafts table

Adds:
- commitments.snoozedUntil (nullable timestamp) — while > now() the commitment
  is hidden from the detected list and not surfaced for triage.
- drafts table — pre-commitment items the user is enriching before they
  graduate into Tasks. Schema: id, userId, title, addedAt, filledFields (JSONB),
  missingFields (JSONB array of field names), isCustomerFacing, hasTemporalLanguage,
  hasExternalParty, snoozedUntil, dismissedAt, createdAt, updatedAt.

Revision ID: d1e2f3a4b5c6
Revises: c0a1b2c3d4e5
Create Date: 2026-04-28

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'd1e2f3a4b5c6'
down_revision = 'c0a1b2c3d4e5'
branch_labels = None
depends_on = None


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === commitments.snoozedUntil (idempotent) ===
    if not _has_column(insp, 'commitments', 'snoozedUntil'):
        op.add_column(
            'commitments',
            sa.Column('snoozedUntil', postgresql.TIMESTAMP(timezone=True), nullable=True),
        )
    if not _has_index(insp, 'commitments', 'idx_commitment_snoozed_until'):
        op.create_index(
            'idx_commitment_snoozed_until',
            'commitments',
            ['snoozedUntil'],
        )

    # === drafts table (idempotent) ===
    if 'drafts' not in insp.get_table_names():
        op.create_table(
            'drafts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                'userId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('users.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('title', sa.String(length=300), nullable=False),
            sa.Column(
                'addedAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column('filledFields', postgresql.JSONB, nullable=True),
            sa.Column('missingFields', postgresql.JSONB, nullable=True),
            sa.Column('isCustomerFacing', sa.Boolean(), nullable=False, server_default=sa.text('false')),
            sa.Column('hasTemporalLanguage', sa.Boolean(), nullable=False, server_default=sa.text('false')),
            sa.Column('hasExternalParty', sa.Boolean(), nullable=False, server_default=sa.text('false')),
            sa.Column('snoozedUntil', postgresql.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('dismissedAt', postgresql.TIMESTAMP(timezone=True), nullable=True),
            sa.Column('graduatedTaskId', postgresql.UUID(as_uuid=True), nullable=True),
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
        )

    # Re-inspect (table may have just been created)
    insp = inspect(bind)
    if 'drafts' in insp.get_table_names():
        if not _has_index(insp, 'drafts', 'idx_draft_user'):
            op.create_index('idx_draft_user', 'drafts', ['userId'])
        if not _has_index(insp, 'drafts', 'idx_draft_active'):
            op.create_index('idx_draft_active', 'drafts', ['userId', 'dismissedAt', 'graduatedTaskId'])
        if not _has_index(insp, 'drafts', 'idx_draft_snoozed'):
            op.create_index('idx_draft_snoozed', 'drafts', ['snoozedUntil'])


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'drafts' in insp.get_table_names():
        for idx in ('idx_draft_snoozed', 'idx_draft_active', 'idx_draft_user'):
            if _has_index(insp, 'drafts', idx):
                op.drop_index(idx, table_name='drafts')
        op.drop_table('drafts')

    insp = inspect(bind)
    if _has_index(insp, 'commitments', 'idx_commitment_snoozed_until'):
        op.drop_index('idx_commitment_snoozed_until', table_name='commitments')
    if _has_column(insp, 'commitments', 'snoozedUntil'):
        op.drop_column('commitments', 'snoozedUntil')
