"""Follow-up Execution (Spec 5) — draft + preference tables, cadence columns, events

- followup_drafts table (+ followupdraftstatus enum)
- counterparty_followup_preferences table (+ followupautodraft enum)
- commitments: priorFollowUpCount, lastFollowUpSentAt, nextFollowUpAt (follow-up cadence clock)
- person_entities: roleConfidence
- commitmenteventtype: follow_up_* event deltas

Revision ID: b1c2d3e4f5a6
Revises: a0b1c2d3e4f5
Create Date: 2026-06-06
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'b1c2d3e4f5a6'
down_revision = 'a0b1c2d3e4f5'
branch_labels = None
depends_on = None


_NEW_EVENT_TYPES = [
    'follow_up_draft_generated',
    'follow_up_sent',
    'follow_up_failed',
    'follow_up_rejected',
    'follow_up_reject_closure_correction',
    'follow_up_superseded',
    'manual_follow_up_detected',
    'follow_up_staleness_prompted',
]


def _has_column(insp, table: str, column: str) -> bool:
    try:
        return any(c['name'] == column for c in insp.get_columns(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # --- enum types (idempotent) ---
    draft_status = sa.Enum(
        'generating', 'ready', 'awaiting_mark_sent', 'sent', 'rejected', 'superseded',
        name='followupdraftstatus',
    )
    auto_draft = sa.Enum('yes', 'no', 'surface_only', name='followupautodraft')
    draft_status.create(bind, checkfirst=True)
    auto_draft.create(bind, checkfirst=True)

    existing_tables = set(insp.get_table_names())

    # --- followup_drafts ---
    if 'followup_drafts' not in existing_tables:
        op.create_table(
            'followup_drafts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('contextId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('contexts.id', ondelete='SET NULL'), nullable=True),
            sa.Column('counterpartyEmailOrDomain', sa.String(), nullable=True),
            sa.Column('threadId', sa.String(), nullable=True),
            sa.Column('leadCommitmentId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('dependencyIds', postgresql.JSONB(), nullable=True),
            sa.Column('status', postgresql.ENUM(
                'generating', 'ready', 'awaiting_mark_sent', 'sent', 'rejected', 'superseded',
                name='followupdraftstatus', create_type=False),
                nullable=False, server_default='generating'),
            sa.Column('toneLevel', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('subject', sa.Text(), nullable=True),
            sa.Column('body', sa.Text(), nullable=True),
            sa.Column('edited', sa.Boolean(), nullable=False, server_default='false'),
            sa.Column('editDiff', postgresql.JSONB(), nullable=True),
            sa.Column('gmailDraftId', sa.String(), nullable=True),
            sa.Column('markSentDeadline', sa.DateTime(timezone=True), nullable=True),
            sa.Column('rejectedReason', sa.String(40), nullable=True),
            sa.Column('rejectTimingOrDraft', sa.String(10), nullable=True),
            sa.Column('rejectFreeText', sa.Text(), nullable=True),
            sa.Column('supersededByDraftId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('supersededReason', sa.String(40), nullable=True),
            sa.Column('briefingBundleRef', sa.String(), nullable=True),
            sa.Column('generatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
            sa.Column('sentAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
        )
        op.create_index('idx_followup_draft_user', 'followup_drafts', ['userId'])
        op.create_index('idx_followup_draft_active', 'followup_drafts',
                        ['userId', 'contextId', 'counterpartyEmailOrDomain', 'status'])
        op.create_index('idx_followup_draft_thread', 'followup_drafts', ['userId', 'threadId', 'status'])
        op.create_index('idx_followup_draft_marksent', 'followup_drafts', ['status', 'markSentDeadline'])

    # --- counterparty_followup_preferences ---
    if 'counterparty_followup_preferences' not in existing_tables:
        op.create_table(
            'counterparty_followup_preferences',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True),
                      sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('counterpartyEmailOrDomain', sa.String(), nullable=False),
            sa.Column('autoDraft', postgresql.ENUM(
                'yes', 'no', 'surface_only', name='followupautodraft', create_type=False),
                nullable=False, server_default='yes'),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('now()')),
            sa.UniqueConstraint('userId', 'counterpartyEmailOrDomain', name='uq_followup_pref_user_counterparty'),
        )
        op.create_index('idx_followup_pref_lookup', 'counterparty_followup_preferences',
                        ['userId', 'counterpartyEmailOrDomain'])

    # --- commitments follow-up cadence columns ---
    if not _has_column(insp, 'commitments', 'priorFollowUpCount'):
        op.add_column('commitments',
                      sa.Column('priorFollowUpCount', sa.Integer(), nullable=False, server_default='0'))
    if not _has_column(insp, 'commitments', 'lastFollowUpSentAt'):
        op.add_column('commitments', sa.Column('lastFollowUpSentAt', sa.DateTime(timezone=True), nullable=True))
    if not _has_column(insp, 'commitments', 'nextFollowUpAt'):
        op.add_column('commitments', sa.Column('nextFollowUpAt', sa.DateTime(timezone=True), nullable=True))

    # --- person_entities role confidence ---
    if not _has_column(insp, 'person_entities', 'roleConfidence'):
        op.add_column('person_entities', sa.Column('roleConfidence', sa.String(10), nullable=True))

    # --- commitmenteventtype enum appends (non-transactional) ---
    with op.get_context().autocommit_block():
        for v in _NEW_EVENT_TYPES:
            op.execute(f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{v}'")


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    # Enum values not removed (Postgres limitation). Drop columns + tables.
    for col in ('nextFollowUpAt', 'lastFollowUpSentAt', 'priorFollowUpCount'):
        if _has_column(insp, 'commitments', col):
            op.drop_column('commitments', col)
    if _has_column(insp, 'person_entities', 'roleConfidence'):
        op.drop_column('person_entities', 'roleConfidence')
    tables = set(insp.get_table_names())
    if 'counterparty_followup_preferences' in tables:
        op.drop_table('counterparty_followup_preferences')
    if 'followup_drafts' in tables:
        op.drop_table('followup_drafts')
    sa.Enum(name='followupdraftstatus').drop(bind, checkfirst=True)
    sa.Enum(name='followupautodraft').drop(bind, checkfirst=True)
