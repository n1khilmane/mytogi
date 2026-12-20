"""Baseline bootstrap — create the pre-Alembic tables that came from create_all.

New chain root. Historically the schema baseline predated Alembic and was
created by ``Base.metadata.create_all`` (db_init.py); migration 001 ALTERs
tables it never creates. This migration creates those 9 tables in their
pre-001 shape so ``alembic upgrade head`` can build a fresh, empty database
end-to-end without db_init.py. Every statement is guarded, so on any
existing database (already past 001) this is never executed anyway —
Alembic only walks it on a fresh DB.

Columns added by later migrations are deliberately absent here — the chain
adds them, exactly as it did historically. ``tasks.priority``,
``ai_suggestions.suggestedPriority`` and ``execution_telemetry.priority``
are created as VARCHAR (the pre-004 shape); migration 004 converts them to
INTEGER.

Revision ID: 000_baseline
Revises:
Create Date: 2026-08-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '000_baseline'
down_revision = None
branch_labels = None
depends_on = None


def _table_exists(table: str) -> bool:
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_name = :table"
    ), {"table": table})
    return result.fetchone() is not None


def _index_exists(index_name: str) -> bool:
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_indexes WHERE indexname = :name"
    ), {"name": index_name})
    return result.fetchone() is not None


def _enum(name: str, *values: str) -> None:
    joined = ", ".join(f"'{v}'" for v in values)
    op.execute(f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = '{name}') THEN
                CREATE TYPE {name} AS ENUM ({joined});
            END IF;
        END $$;
    """)


def upgrade() -> None:
    # Enum types used by the baseline columns. Later ALTER TYPE ... ADD VALUE
    # IF NOT EXISTS migrations no-op against the full value sets.
    _enum('userrole', 'sdr', 'standard', 'sm')
    _enum('taskstatus', 'not_categorized', 'needs_attention', 'pending', 'scheduled', 'completed')
    _enum('tasksource', 'email', 'meeting', 'manual', 'csv_import')
    # Pre-created historically by create_all; migration 027fcb304772 ADDs columns
    # of this type without creating it (conftest.py has the same workaround).
    _enum('commitmenttype', 'standard', 'response', 'received', 'dependency',
          'closure_event', 'conditional', 'constraint', 'meeting_prep', 'follow_up_pending')

    if not _table_exists('users'):
        op.create_table(
            'users',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('email', sa.String(), nullable=False),
            sa.Column('name', sa.String(), nullable=True),
            sa.Column('passwordHash', sa.String(), nullable=True),
            sa.Column('role', postgresql.ENUM('sdr', 'standard', 'sm', name='userrole', create_type=False), nullable=False),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('googleAccessToken', sa.Text(), nullable=True),
            sa.Column('googleRefreshToken', sa.Text(), nullable=True),
            sa.Column('googleTokenExpiry', sa.DateTime(timezone=True), nullable=True),
            sa.Column('hubspotApiKey', sa.String(), nullable=True),
            sa.Column('hubspotPortalId', sa.String(), nullable=True),
            sa.Column('settings', sa.JSON(), nullable=True),
        )
    if not _index_exists('ix_users_email'):
        op.create_index('ix_users_email', 'users', ['email'], unique=True)

    if not _table_exists('tasks'):
        op.create_table(
            'tasks',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('priority', sa.String(), nullable=False),  # pre-004 shape; 004 converts to INTEGER
            sa.Column('status', postgresql.ENUM('not_categorized', 'needs_attention', 'pending', 'scheduled', 'completed', name='taskstatus', create_type=False), nullable=False),
            sa.Column('estimatedMinutes', sa.Integer(), nullable=True),
            sa.Column('dueDate', sa.DateTime(timezone=True), nullable=True),
            sa.Column('completedAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('source', postgresql.ENUM('email', 'meeting', 'manual', 'csv_import', name='tasksource', create_type=False), nullable=True),
            sa.Column('sourceRef', sa.String(), nullable=True),
            sa.Column('sourceId', sa.String(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.Column('contextReasoning', sa.Text(), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('dealValue', sa.Float(), nullable=True),
            sa.Column('dealStage', sa.String(), nullable=True),
            sa.Column('position', sa.Integer(), nullable=False, server_default='0'),
        )
    for name, cols in [
        ('idx_task_user_status', ['userId', 'status']),
        ('idx_task_user_priority', ['userId', 'priority']),
        ('idx_task_user_due_date', ['userId', 'dueDate']),
        ('idx_task_user_created', ['userId', 'createdAt']),
        ('idx_task_deal_id', ['dealId']),
        ('idx_task_status_priority', ['status', 'priority']),
    ]:
        if not _index_exists(name):
            op.create_index(name, 'tasks', cols)

    if not _table_exists('subtasks'):
        op.create_table(
            'subtasks',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('taskId', postgresql.UUID(as_uuid=True), sa.ForeignKey('tasks.id', ondelete='CASCADE'), nullable=False),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('completed', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )

    if not _table_exists('ai_suggestions'):
        op.create_table(
            'ai_suggestions',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('title', sa.String(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('suggestedPriority', sa.String(), nullable=False),  # pre-004 shape; 004 converts to INTEGER
            sa.Column('estimatedMinutes', sa.Integer(), nullable=False),
            sa.Column('source', postgresql.ENUM('email', 'meeting', 'manual', 'csv_import', name='tasksource', create_type=False), nullable=False),
            sa.Column('sourceRef', sa.String(), nullable=False),
            sa.Column('sourceId', sa.String(), nullable=True),
            sa.Column('suggestedStatus', postgresql.ENUM('not_categorized', 'needs_attention', 'pending', 'scheduled', 'completed', name='taskstatus', create_type=False), nullable=False),
            sa.Column('suggestedDueDate', sa.DateTime(timezone=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('isQuickTask', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('dismissedAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('acceptedAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('dealValue', sa.Float(), nullable=True),
            sa.Column('dealStage', sa.String(), nullable=True),
        )
    for name, cols in [
        ('idx_suggestion_user_dismissed', ['userId', 'dismissedAt']),
        ('idx_suggestion_user_accepted', ['userId', 'acceptedAt']),
    ]:
        if not _index_exists(name):
            op.create_index(name, 'ai_suggestions', cols)

    if not _table_exists('daily_recaps'):
        op.create_table(
            'daily_recaps',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('date', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('tasksCompleted', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('tasksCreated', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('suggestionsAccepted', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('suggestionsDismissed', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('timeSpent', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('userId', 'date', name='uq_daily_recap_user_date'),
        )
    if not _index_exists('idx_daily_recap_user_date'):
        op.create_index('idx_daily_recap_user_date', 'daily_recaps', ['userId', 'date'])

    if not _table_exists('deal_contexts'):
        op.create_table(
            'deal_contexts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('dealId', sa.String(), nullable=False),
            sa.Column('dealName', sa.String(), nullable=False),
            sa.Column('dealValue', sa.Float(), nullable=True),
            sa.Column('dealStage', sa.String(), nullable=True),
            sa.Column('probability', sa.Float(), nullable=True),
            sa.Column('lastActivityAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('dealId'),
        )
    if not _index_exists('idx_deal_context_user'):
        op.create_index('idx_deal_context_user', 'deal_contexts', ['userId'])

    if not _table_exists('execution_telemetry'):
        op.create_table(
            'execution_telemetry',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('taskId', postgresql.UUID(as_uuid=True), sa.ForeignKey('tasks.id', ondelete='SET NULL'), nullable=True),
            sa.Column('suggestionId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('action', sa.String(), nullable=False),
            sa.Column('estimatedMinutes', sa.Integer(), nullable=True),
            sa.Column('actualMinutes', sa.Integer(), nullable=True),
            sa.Column('priority', sa.String(), nullable=True),  # pre-004 shape; 004 converts to INTEGER
            sa.Column('status', postgresql.ENUM('not_categorized', 'needs_attention', 'pending', 'scheduled', 'completed', name='taskstatus', create_type=False), nullable=True),
            sa.Column('telemetry_metadata', sa.JSON(), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    for name, cols in [
        ('idx_telemetry_user_created', ['userId', 'createdAt']),
        ('idx_telemetry_task', ['taskId']),
    ]:
        if not _index_exists(name):
            op.create_index(name, 'execution_telemetry', cols)

    if not _table_exists('emails_processed'):
        op.create_table(
            'emails_processed',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('emailId', sa.String(), nullable=False),
            sa.Column('threadId', sa.String(), nullable=True),
            sa.Column('subject', sa.String(), nullable=False),
            sa.Column('from', sa.String(), nullable=False),
            sa.Column('processedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('actionItemsExtracted', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('emailId'),
        )
    if not _index_exists('idx_email_processed_user_date'):
        op.create_index('idx_email_processed_user_date', 'emails_processed', ['userId', 'processedAt'])

    if not _table_exists('meetings_processed'):
        op.create_table(
            'meetings_processed',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('meetingId', sa.String(), nullable=False),
            sa.Column('meetingName', sa.String(), nullable=False),
            sa.Column('transcript', sa.Text(), nullable=True),
            sa.Column('processedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('actionItemsExtracted', sa.Integer(), nullable=False, server_default='0'),
            sa.UniqueConstraint('meetingId'),
        )
    if not _index_exists('idx_meeting_processed_user_date'):
        op.create_index('idx_meeting_processed_user_date', 'meetings_processed', ['userId', 'processedAt'])


def downgrade() -> None:
    op.drop_table('meetings_processed')
    op.drop_table('emails_processed')
    op.drop_table('execution_telemetry')
    op.drop_table('deal_contexts')
    op.drop_table('daily_recaps')
    op.drop_table('ai_suggestions')
    op.drop_table('subtasks')
    op.drop_table('tasks')
    op.drop_table('users')
    op.execute("DROP TYPE IF EXISTS tasksource")
    op.execute("DROP TYPE IF EXISTS taskstatus")
    op.execute("DROP TYPE IF EXISTS userrole")
