"""Follow-up system foundation — Spec 4 status schema + closure columns

Phase 1/2 of the Follow-up feature set (specs 4/5/6):
- commitmentstatus: add holding statuses closure_pending_review, stale_pending_validation
  (Spec 2 system-of-record dependency status schema).
- commitmenteventtype: add Counterparty Commitment Completion Detection (Spec 4) event deltas.
- feedbacktype: add cross-spec correction types (confirm/reject/undo/reopen).
- commitments: add closureReason, closureEngagementState, priorUndoCount (Spec 4).

DateSource.explicit_counterparty, ClosureChannel.user_action/inbound_signal_match,
EvaluationDecision.close_fulfilled/close_moot are String-backed (closureChannel/dateSource
are String columns; EvaluationDecision is transient) — no enum ALTER needed.

Revision ID: a0b1c2d3e4f5
Revises: f9a6c4e3d2b1
Create Date: 2026-06-06
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = 'a0b1c2d3e4f5'
down_revision = 'f9a6c4e3d2b1'
branch_labels = None
depends_on = None


_NEW_STATUS = ['closure_pending_review', 'stale_pending_validation']
_NEW_EVENT_TYPES = [
    'closure_suggested_low_confidence',
    'closure_suggestion_confirmed',
    'closure_suggestion_dismissed',
    'closure_suggestion_expired',
    'closure_rejected',
    'closure_undone_counterparty',
    'context_completion_cascaded',
    'date_update_suggested',
    'closure_engagement_state_transition',
    'dependency_closed',
]
_NEW_FEEDBACK_TYPES = ['confirm', 'reject', 'undo', 'reopen']


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === commitments — Spec 4 closure columns ===
    if not _has_column(insp, 'commitments', 'closureReason'):
        op.add_column('commitments', sa.Column('closureReason', sa.String(length=40), nullable=True))
    if not _has_column(insp, 'commitments', 'closureEngagementState'):
        op.add_column('commitments', sa.Column('closureEngagementState', sa.String(length=20), nullable=True))
    if not _has_column(insp, 'commitments', 'priorUndoCount'):
        op.add_column(
            'commitments',
            sa.Column('priorUndoCount', sa.Integer(), nullable=False, server_default='0'),
        )

    # === enum appends ===
    # Postgres ALTER TYPE ADD VALUE cannot run inside a transaction block;
    # alembic's autocommit_block handles that.
    with op.get_context().autocommit_block():
        for new_value in _NEW_STATUS:
            op.execute(f"ALTER TYPE commitmentstatus ADD VALUE IF NOT EXISTS '{new_value}'")
        for new_value in _NEW_EVENT_TYPES:
            op.execute(f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{new_value}'")
        for new_value in _NEW_FEEDBACK_TYPES:
            op.execute(f"ALTER TYPE feedbacktype ADD VALUE IF NOT EXISTS '{new_value}'")


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # Enum values are not removed on downgrade — Postgres has no clean way to drop a
    # single enum value and referencing rows would break. Columns can be dropped.
    for col in ('priorUndoCount', 'closureEngagementState', 'closureReason'):
        if _has_column(insp, 'commitments', col):
            op.drop_column('commitments', col)
