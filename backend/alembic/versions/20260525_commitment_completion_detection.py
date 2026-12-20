"""commitment completion detection — closure fields, event types, EmailProcessed.kind

Adds:
- Commitment closure fields: completedAt, closureChannel, closureConfidence,
  closureArtifactId, closureDetectionAt, closureVerificationAt, closureSuppressed
- CommitmentEventType enum values for the 9 completion event variants
- ClosureChannel enum (manual | outbound_match | inbound_implicit | task_cascade) —
  stored as String(20) on Commitment.closureChannel, the enum is a python-side helper
- EmailProcessed.kind discriminator (inbox | sent) so the two scan branches
  dedup independently
- idx_commitment_open_lookup index on (userId, status, counterpartyEmailOrDomain)
  for the per-email Ch2/Ch3 candidate scan

Revision ID: d7f4a2c1b9e0
Revises: c5a3b1d8e7f4
Create Date: 2026-05-25
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'd7f4a2c1b9e0'
down_revision = 'c5a3b1d8e7f4'
branch_labels = None
depends_on = None


_NEW_EVENT_TYPES = [
    "completion_manual",
    "completion_auto_closed",
    "completion_confirm_prompted",
    "completion_confirm_viewed",
    "completion_confirm_accepted",
    "completion_confirm_dismissed",
    "completion_confirm_expired",
    "completion_partial_prompted",
    "completion_undo",
]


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

    # === commitments: closure fields ===
    if not _has_column(insp, 'commitments', 'completedAt'):
        op.add_column('commitments', sa.Column('completedAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    if not _has_column(insp, 'commitments', 'closureChannel'):
        op.add_column('commitments', sa.Column('closureChannel', sa.String(length=20), nullable=True))
    if not _has_column(insp, 'commitments', 'closureConfidence'):
        op.add_column('commitments', sa.Column('closureConfidence', sa.Float(), nullable=True))
    if not _has_column(insp, 'commitments', 'closureArtifactId'):
        op.add_column('commitments', sa.Column('closureArtifactId', sa.String(), nullable=True))
    if not _has_column(insp, 'commitments', 'closureDetectionAt'):
        op.add_column('commitments', sa.Column('closureDetectionAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    if not _has_column(insp, 'commitments', 'closureVerificationAt'):
        op.add_column('commitments', sa.Column('closureVerificationAt', postgresql.TIMESTAMP(timezone=True), nullable=True))
    if not _has_column(insp, 'commitments', 'closureSuppressed'):
        op.add_column('commitments', sa.Column('closureSuppressed', postgresql.JSONB(), nullable=True))

    # === idx_commitment_open_lookup ===
    if not _has_index(insp, 'commitments', 'idx_commitment_open_lookup'):
        op.create_index(
            'idx_commitment_open_lookup',
            'commitments',
            ['userId', 'status', 'counterpartyEmailOrDomain'],
            unique=False,
        )

    # === emails_processed.kind ===
    if not _has_column(insp, 'emails_processed', 'kind'):
        op.add_column(
            'emails_processed',
            sa.Column('kind', sa.String(length=10), nullable=False, server_default='inbox'),
        )

    # === commitmenteventtype enum — append new values ===
    # Postgres ALTER TYPE ADD VALUE cannot run inside a transaction block in
    # older versions; psycopg2 + alembic's autocommit_block handles that.
    with op.get_context().autocommit_block():
        for new_value in _NEW_EVENT_TYPES:
            op.execute(
                f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{new_value}'"
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # We do NOT remove enum values on downgrade — Postgres has no clean way to
    # drop a single enum value, and any rows referencing them would break.
    # Closure columns and index can be dropped safely.

    if _has_index(insp, 'commitments', 'idx_commitment_open_lookup'):
        op.drop_index('idx_commitment_open_lookup', table_name='commitments')

    if _has_column(insp, 'emails_processed', 'kind'):
        op.drop_column('emails_processed', 'kind')

    for col in (
        'closureSuppressed',
        'closureVerificationAt',
        'closureDetectionAt',
        'closureArtifactId',
        'closureConfidence',
        'closureChannel',
        'completedAt',
    ):
        if _has_column(insp, 'commitments', col):
            op.drop_column('commitments', col)
