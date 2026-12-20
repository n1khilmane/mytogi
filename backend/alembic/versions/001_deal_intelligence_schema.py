"""Add deal intelligence schema - contacts, thread_summaries, signal_logs, and priority fields

Revision ID: 001_deal_intelligence
Revises:
Create Date: 2026-02-03

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '001_deal_intelligence'
down_revision = '000_baseline'  # baseline bootstrap creates the pre-Alembic tables this migration ALTERs
branch_labels = None
depends_on = None


def _column_exists(table: str, column: str) -> bool:
    """Check if a column already exists in a table."""
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.columns "
        "WHERE table_name = :table AND column_name = :column"
    ), {"table": table, "column": column})
    return result.fetchone() is not None


def _index_exists(index_name: str) -> bool:
    """Check if an index already exists."""
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_indexes WHERE indexname = :name"
    ), {"name": index_name})
    return result.fetchone() is not None


def _table_exists(table: str) -> bool:
    """Check if a table already exists."""
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM information_schema.tables WHERE table_name = :table"
    ), {"table": table})
    return result.fetchone() is not None


def upgrade() -> None:
    # Enum types — DO block guards because CREATE TYPE has no IF NOT EXISTS
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = 'prioritylevel') THEN
                CREATE TYPE prioritylevel AS ENUM ('P0', 'P1', 'P2', 'P3', 'P4');
            END IF;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = 'stakeholderpower') THEN
                CREATE TYPE stakeholderpower AS ENUM ('unknown', 'end_user', 'influencer', 'champion', 'decision_maker', 'executive');
            END IF;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = 'contactsentiment') THEN
                CREATE TYPE contactsentiment AS ENUM ('negative', 'neutral', 'positive');
            END IF;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = 'threadstatus') THEN
                CREATE TYPE threadstatus AS ENUM ('active', 'waiting', 'closed');
            END IF;
        END $$;
    """)
    op.execute("""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_type WHERE typname = 'signalsourcetype') THEN
                CREATE TYPE signalsourcetype AS ENUM ('email', 'meeting', 'hubspot', 'manual');
            END IF;
        END $$;
    """)

    # ---------------------------------------------------------------------------
    # ALTER existing tables — the only thing create_all will NOT have done
    # ---------------------------------------------------------------------------

    # deal_contexts
    if not _column_exists('deal_contexts', 'snapshot'):
        op.add_column('deal_contexts', sa.Column('snapshot', postgresql.JSONB, nullable=True))
    if not _column_exists('deal_contexts', 'snapshotVersion'):
        op.add_column('deal_contexts', sa.Column('snapshotVersion', sa.Integer(), nullable=False, server_default='0'))
    if not _column_exists('deal_contexts', 'tokenCount'):
        op.add_column('deal_contexts', sa.Column('tokenCount', sa.Integer(), nullable=True))
    if not _column_exists('deal_contexts', 'lastCompressedAt'):
        op.add_column('deal_contexts', sa.Column('lastCompressedAt', sa.DateTime(timezone=True), nullable=True))
    if not _index_exists('idx_deal_context_snapshot_version'):
        op.create_index('idx_deal_context_snapshot_version', 'deal_contexts', ['snapshotVersion'])

    # tasks
    if not _column_exists('tasks', 'priorityLevel'):
        op.add_column('tasks', sa.Column('priorityLevel', postgresql.ENUM('P0', 'P1', 'P2', 'P3', 'P4', name='prioritylevel', create_type=False), nullable=True))
    if not _column_exists('tasks', 'urgencyScore'):
        op.add_column('tasks', sa.Column('urgencyScore', sa.Integer(), nullable=True))
    if not _column_exists('tasks', 'importanceScore'):
        op.add_column('tasks', sa.Column('importanceScore', sa.Integer(), nullable=True))
    if not _column_exists('tasks', 'priorityExplanation'):
        op.add_column('tasks', sa.Column('priorityExplanation', sa.Text(), nullable=True))
    if not _column_exists('tasks', 'signalIds'):
        op.add_column('tasks', sa.Column('signalIds', postgresql.JSONB, nullable=True))
    if not _index_exists('idx_task_priority_level'):
        op.create_index('idx_task_priority_level', 'tasks', ['priorityLevel'])

    # ai_suggestions
    if not _column_exists('ai_suggestions', 'priorityLevel'):
        op.add_column('ai_suggestions', sa.Column('priorityLevel', postgresql.ENUM('P0', 'P1', 'P2', 'P3', 'P4', name='prioritylevel', create_type=False), nullable=True))
    if not _column_exists('ai_suggestions', 'urgencyScore'):
        op.add_column('ai_suggestions', sa.Column('urgencyScore', sa.Integer(), nullable=True))
    if not _column_exists('ai_suggestions', 'importanceScore'):
        op.add_column('ai_suggestions', sa.Column('importanceScore', sa.Integer(), nullable=True))
    if not _column_exists('ai_suggestions', 'priorityExplanation'):
        op.add_column('ai_suggestions', sa.Column('priorityExplanation', sa.Text(), nullable=True))
    if not _column_exists('ai_suggestions', 'extractedSignals'):
        op.add_column('ai_suggestions', sa.Column('extractedSignals', postgresql.JSONB, nullable=True))
    if not _index_exists('idx_suggestion_priority_level'):
        op.create_index('idx_suggestion_priority_level', 'ai_suggestions', ['priorityLevel'])

    # ---------------------------------------------------------------------------
    # New tables — guarded because create_all may have already made them
    # ---------------------------------------------------------------------------

    if not _table_exists('contacts'):
        op.create_table(
            'contacts',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('dealContextId', postgresql.UUID(as_uuid=True), sa.ForeignKey('deal_contexts.id', ondelete='CASCADE'), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('email', sa.String(), nullable=False),
            sa.Column('name', sa.String(), nullable=True),
            sa.Column('company', sa.String(), nullable=True),
            sa.Column('title', sa.String(), nullable=True),
            sa.Column('inferredRole', sa.String(), nullable=True),
            sa.Column('powerLevel', postgresql.ENUM('unknown', 'end_user', 'influencer', 'champion', 'decision_maker', 'executive', name='stakeholderpower', create_type=False), nullable=False, server_default='unknown'),
            sa.Column('sentiment', postgresql.ENUM('negative', 'neutral', 'positive', name='contactsentiment', create_type=False), nullable=False, server_default='neutral'),
            sa.Column('lastContactAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('totalInteractions', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint('userId', 'email', name='uq_contact_user_email'),
        )
    if not _index_exists('idx_contact_user'):
        op.create_index('idx_contact_user', 'contacts', ['userId'])
    if not _index_exists('idx_contact_deal'):
        op.create_index('idx_contact_deal', 'contacts', ['dealId'])
    if not _index_exists('idx_contact_email'):
        op.create_index('idx_contact_email', 'contacts', ['email'])

    if not _table_exists('thread_summaries'):
        op.create_table(
            'thread_summaries',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('dealContextId', postgresql.UUID(as_uuid=True), sa.ForeignKey('deal_contexts.id', ondelete='CASCADE'), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('threadId', sa.String(), unique=True, nullable=False),
            sa.Column('subject', sa.String(), nullable=False),
            sa.Column('summary', sa.Text(), nullable=True),
            sa.Column('pendingAction', sa.Text(), nullable=True),
            sa.Column('status', postgresql.ENUM('active', 'waiting', 'closed', name='threadstatus', create_type=False), nullable=False, server_default='active'),
            sa.Column('participants', postgresql.JSONB, nullable=True),
            sa.Column('lastMessageAt', sa.DateTime(timezone=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column('updatedAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    if not _index_exists('idx_thread_summary_user'):
        op.create_index('idx_thread_summary_user', 'thread_summaries', ['userId'])
    if not _index_exists('idx_thread_summary_deal'):
        op.create_index('idx_thread_summary_deal', 'thread_summaries', ['dealId'])
    if not _index_exists('idx_thread_summary_status'):
        op.create_index('idx_thread_summary_status', 'thread_summaries', ['status'])

    if not _table_exists('signal_logs'):
        op.create_table(
            'signal_logs',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('dealContextId', postgresql.UUID(as_uuid=True), sa.ForeignKey('deal_contexts.id', ondelete='CASCADE'), nullable=True),
            sa.Column('dealId', sa.String(), nullable=True),
            sa.Column('sourceType', postgresql.ENUM('email', 'meeting', 'hubspot', 'manual', name='signalsourcetype', create_type=False), nullable=False),
            sa.Column('sourceId', sa.String(), nullable=False),
            sa.Column('signals', postgresql.JSONB, nullable=False),
            sa.Column('urgencyScore', sa.Integer(), nullable=True),
            sa.Column('importanceScore', sa.Integer(), nullable=True),
            sa.Column('computedPriority', postgresql.ENUM('P0', 'P1', 'P2', 'P3', 'P4', name='prioritylevel', create_type=False), nullable=True),
            sa.Column('snapshotVersionBefore', sa.Integer(), nullable=True),
            sa.Column('snapshotDelta', postgresql.JSONB, nullable=True),
            sa.Column('tasksCreated', postgresql.JSONB, nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
    if not _index_exists('idx_signal_log_user'):
        op.create_index('idx_signal_log_user', 'signal_logs', ['userId'])
    if not _index_exists('idx_signal_log_deal'):
        op.create_index('idx_signal_log_deal', 'signal_logs', ['dealId'])
    if not _index_exists('idx_signal_log_source'):
        op.create_index('idx_signal_log_source', 'signal_logs', ['sourceType', 'sourceId'])
    if not _index_exists('idx_signal_log_created'):
        op.create_index('idx_signal_log_created', 'signal_logs', ['createdAt'])


def downgrade() -> None:
    op.drop_index('idx_signal_log_created', 'signal_logs')
    op.drop_index('idx_signal_log_source', 'signal_logs')
    op.drop_index('idx_signal_log_deal', 'signal_logs')
    op.drop_index('idx_signal_log_user', 'signal_logs')
    op.drop_table('signal_logs')

    op.drop_index('idx_thread_summary_status', 'thread_summaries')
    op.drop_index('idx_thread_summary_deal', 'thread_summaries')
    op.drop_index('idx_thread_summary_user', 'thread_summaries')
    op.drop_table('thread_summaries')

    op.drop_index('idx_contact_email', 'contacts')
    op.drop_index('idx_contact_deal', 'contacts')
    op.drop_index('idx_contact_user', 'contacts')
    op.drop_table('contacts')

    op.drop_index('idx_suggestion_priority_level', 'ai_suggestions')
    op.drop_column('ai_suggestions', 'extractedSignals')
    op.drop_column('ai_suggestions', 'priorityExplanation')
    op.drop_column('ai_suggestions', 'importanceScore')
    op.drop_column('ai_suggestions', 'urgencyScore')
    op.drop_column('ai_suggestions', 'priorityLevel')

    op.drop_index('idx_task_priority_level', 'tasks')
    op.drop_column('tasks', 'signalIds')
    op.drop_column('tasks', 'priorityExplanation')
    op.drop_column('tasks', 'importanceScore')
    op.drop_column('tasks', 'urgencyScore')
    op.drop_column('tasks', 'priorityLevel')

    op.drop_index('idx_deal_context_snapshot_version', 'deal_contexts')
    op.drop_column('deal_contexts', 'lastCompressedAt')
    op.drop_column('deal_contexts', 'tokenCount')
    op.drop_column('deal_contexts', 'snapshotVersion')
    op.drop_column('deal_contexts', 'snapshot')

    op.execute("DROP TYPE IF EXISTS signalsourcetype")
    op.execute("DROP TYPE IF EXISTS threadstatus")
    op.execute("DROP TYPE IF EXISTS contactsentiment")
    op.execute("DROP TYPE IF EXISTS stakeholderpower")
    op.execute("DROP TYPE IF EXISTS prioritylevel")
