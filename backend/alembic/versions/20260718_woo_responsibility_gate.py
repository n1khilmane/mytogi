"""WOO responsibility gate: contexts.responsibilityAssessment + commitments.suppressedByGate

Revision ID: f5a6b7c8d9e0
Revises: e4f5a6b7c8d9
Create Date: 2026-07-18
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect


revision = 'f5a6b7c8d9e0'
down_revision = 'e4f5a6b7c8d9'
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

    # Gate A cache — one "who is responsible for this context?" decision per context.
    if not _has_column(insp, 'contexts', 'responsibilityAssessment'):
        op.add_column(
            'contexts',
            sa.Column('responsibilityAssessment', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        )

    # Gate B marker — a counterparty record hidden by the gate (recoverable).
    if not _has_column(insp, 'commitments', 'suppressedByGate'):
        op.add_column(
            'commitments',
            sa.Column('suppressedByGate', sa.String(length=20), nullable=True),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if _has_column(insp, 'commitments', 'suppressedByGate'):
        op.drop_column('commitments', 'suppressedByGate')
    if _has_column(insp, 'contexts', 'responsibilityAssessment'):
        op.drop_column('contexts', 'responsibilityAssessment')
