"""commitment architecture: accounts, contexts, commitments, event log, person entities, user profiles

Revision ID: 005_commitment_arch
Revises: 027fcb304772
Create Date: 2026-03-29

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect as sa_inspect

revision = '005_commitment_arch'
down_revision = '027fcb304772'
branch_labels = None
depends_on = None


def _table_exists(name):
    return sa_inspect(op.get_bind()).has_table(name)


def upgrade() -> None:
    # Create enum types idempotently (dev mode init_db may have already created them)
    op.execute("DO $$ BEGIN CREATE TYPE accounttype AS ENUM ('customer', 'partner', 'distributor', 'kol', 'collaborator', 'regulatory_body'); EXCEPTION WHEN duplicate_object THEN null; END $$;")
    op.execute("DO $$ BEGIN CREATE TYPE contexttype AS ENUM ('program', 'project', 'deal'); EXCEPTION WHEN duplicate_object THEN null; END $$;")
    op.execute("DO $$ BEGIN CREATE TYPE commitmentdirection AS ENUM ('made', 'received'); EXCEPTION WHEN duplicate_object THEN null; END $$;")
    op.execute("DO $$ BEGIN CREATE TYPE commitmentexplicitness AS ENUM ('explicit', 'implicit'); EXCEPTION WHEN duplicate_object THEN null; END $$;")
    op.execute("DO $$ BEGIN CREATE TYPE commitmentstatus AS ENUM ('detected', 'pending', 'completed', 'dismissed', 'escalated'); EXCEPTION WHEN duplicate_object THEN null; END $$;")
    op.execute("DO $$ BEGIN CREATE TYPE commitmenteventtype AS ENUM ('detected', 'contextualized', 'priority_scored', 'status_changed', 'dependency_created', 'dependency_resolved', 'agent_action', 'human_action', 'escalated'); EXCEPTION WHEN duplicate_object THEN null; END $$;")

    # --- accounts ---
    if not _table_exists('accounts'):
        op.create_table(
            'accounts',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('accountType', postgresql.ENUM('customer', 'partner', 'distributor', 'kol', 'collaborator', 'regulatory_body', name='accounttype', create_type=False), nullable=False),
            sa.Column('systemRefs', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('stakeholderMap', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('communicationBaseline', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updatedAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('idx_account_user', 'accounts', ['userId'])

    # --- contexts ---
    if not _table_exists('contexts'):
        op.create_table(
            'contexts',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('type', postgresql.ENUM('program', 'project', 'deal', name='contexttype', create_type=False), nullable=False),
            sa.Column('name', sa.String(), nullable=False),
            sa.Column('accountId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('accountIds', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('parentContextId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('stage', sa.String(), nullable=True),
            sa.Column('healthScore', sa.Integer(), nullable=False, server_default=sa.text('50')),
            sa.Column('legacyDealContextId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updatedAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['accountId'], ['accounts.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['parentContextId'], ['contexts.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['legacyDealContextId'], ['deal_contexts.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('idx_context_user', 'contexts', ['userId'])
        op.create_index('idx_context_type', 'contexts', ['type'])
        op.create_index('idx_context_parent', 'contexts', ['parentContextId'])
        op.create_index('idx_context_account', 'contexts', ['accountId'])

    # --- commitments ---
    if not _table_exists('commitments'):
        op.create_table(
            'commitments',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('primaryContextId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('secondaryContextIds', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('type', postgresql.ENUM('standard', 'response', 'received', 'dependency', 'closure_event', 'conditional', 'constraint', 'meeting_prep', 'follow_up_pending', name='commitmenttype', create_type=False), nullable=False, server_default='standard'),
            sa.Column('direction', postgresql.ENUM('made', 'received', name='commitmentdirection', create_type=False), nullable=False, server_default='made'),
            sa.Column('explicitOrImplicit', postgresql.ENUM('explicit', 'implicit', name='commitmentexplicitness', create_type=False), nullable=True),
            sa.Column('owner', sa.String(), nullable=True),
            sa.Column('recipient', sa.String(), nullable=True),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('sourceText', sa.Text(), nullable=True),
            sa.Column('flags', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('confidence', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('status', postgresql.ENUM('detected', 'pending', 'completed', 'dismissed', 'escalated', name='commitmentstatus', create_type=False), nullable=False, server_default='detected'),
            sa.Column('deadlines', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('dependencies', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('priorityScore', sa.Float(), nullable=True),
            sa.Column('priorityJustification', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('timeDecayMultiplier', sa.Float(), nullable=True),
            sa.Column('finalScore', sa.Float(), nullable=True),
            sa.Column('scoreStaleness', sa.DateTime(timezone=True), nullable=True),
            sa.Column('sourceType', postgresql.ENUM('email', 'meeting', 'hubspot', 'manual', name='signalsourcetype', create_type=False), nullable=True),
            sa.Column('sourceId', sa.String(), nullable=True),
            sa.Column('legacySuggestionId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('legacyTaskId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updatedAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['primaryContextId'], ['contexts.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('idx_commitment_user', 'commitments', ['userId'])
        op.create_index('idx_commitment_context', 'commitments', ['primaryContextId'])
        op.create_index('idx_commitment_status', 'commitments', ['status'])
        op.create_index('idx_commitment_source', 'commitments', ['sourceType', 'sourceId'])
        op.create_index('idx_commitment_type', 'commitments', ['type'])
        op.create_index('idx_commitment_final_score', 'commitments', ['finalScore'])

    # --- commitment_event_log ---
    if not _table_exists('commitment_event_log'):
        op.create_table(
            'commitment_event_log',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('commitmentId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('contextId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('eventType', postgresql.ENUM('detected', 'contextualized', 'priority_scored', 'status_changed', 'dependency_created', 'dependency_resolved', 'agent_action', 'human_action', 'escalated', name='commitmenteventtype', create_type=False), nullable=False),
            sa.Column('actor', sa.String(), nullable=True),
            sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['commitmentId'], ['commitments.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['contextId'], ['contexts.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('idx_event_log_commitment', 'commitment_event_log', ['commitmentId'])
        op.create_index('idx_event_log_context', 'commitment_event_log', ['contextId'])
        op.create_index('idx_event_log_user', 'commitment_event_log', ['userId'])
        op.create_index('idx_event_log_type', 'commitment_event_log', ['eventType'])
        op.create_index('idx_event_log_created', 'commitment_event_log', ['createdAt'])

    # --- person_entities ---
    if not _table_exists('person_entities'):
        op.create_table(
            'person_entities',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('canonicalEmail', sa.String(), nullable=False),
            sa.Column('displayName', sa.String(), nullable=True),
            sa.Column('identities', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('accountId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('roleClassification', sa.String(), nullable=True),
            sa.Column('communicationBaseline', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('legacyContactId', postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updatedAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['accountId'], ['accounts.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['legacyContactId'], ['contacts.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('userId', 'canonicalEmail', name='uq_person_entity_user_email'),
        )
        op.create_index('idx_person_entity_user', 'person_entities', ['userId'])
        op.create_index('idx_person_entity_account', 'person_entities', ['accountId'])

    # --- user_responsibility_profiles ---
    if not _table_exists('user_responsibility_profiles'):
        op.create_table(
            'user_responsibility_profiles',
            sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('userId', postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column('roleDescription', sa.Text(), nullable=True),
            sa.Column('coreAreas', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('quarterlyPriorities', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('reportingStructure', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('createdAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.Column('updatedAt', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
            sa.ForeignKeyConstraint(['userId'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('userId', name='uq_resp_profile_user'),
        )
        op.create_index('idx_resp_profile_user', 'user_responsibility_profiles', ['userId'])

    # --- Modify existing tables (idempotent) ---
    op.execute("ALTER TABLE emails_processed ADD COLUMN IF NOT EXISTS \"killFilterPassed\" BOOLEAN")
    op.execute("ALTER TABLE emails_processed ADD COLUMN IF NOT EXISTS \"commitmentIds\" JSONB")
    op.execute("ALTER TABLE meetings_processed ADD COLUMN IF NOT EXISTS \"commitmentIds\" JSONB")


def downgrade() -> None:
    op.drop_column('meetings_processed', 'commitmentIds')
    op.drop_column('emails_processed', 'commitmentIds')
    op.drop_column('emails_processed', 'killFilterPassed')

    op.drop_index('idx_resp_profile_user', table_name='user_responsibility_profiles')
    op.drop_table('user_responsibility_profiles')

    op.drop_index('idx_person_entity_account', table_name='person_entities')
    op.drop_index('idx_person_entity_user', table_name='person_entities')
    op.drop_table('person_entities')

    op.drop_index('idx_event_log_created', table_name='commitment_event_log')
    op.drop_index('idx_event_log_type', table_name='commitment_event_log')
    op.drop_index('idx_event_log_user', table_name='commitment_event_log')
    op.drop_index('idx_event_log_context', table_name='commitment_event_log')
    op.drop_index('idx_event_log_commitment', table_name='commitment_event_log')
    op.drop_table('commitment_event_log')

    op.drop_index('idx_commitment_final_score', table_name='commitments')
    op.drop_index('idx_commitment_type', table_name='commitments')
    op.drop_index('idx_commitment_source', table_name='commitments')
    op.drop_index('idx_commitment_status', table_name='commitments')
    op.drop_index('idx_commitment_context', table_name='commitments')
    op.drop_index('idx_commitment_user', table_name='commitments')
    op.drop_table('commitments')

    op.drop_index('idx_context_account', table_name='contexts')
    op.drop_index('idx_context_parent', table_name='contexts')
    op.drop_index('idx_context_type', table_name='contexts')
    op.drop_index('idx_context_user', table_name='contexts')
    op.drop_table('contexts')

    op.drop_index('idx_account_user', table_name='accounts')
    op.drop_table('accounts')

    # Drop new enum types
    sa.Enum(name='commitmenteventtype').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='commitmentstatus').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='commitmentexplicitness').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='commitmentdirection').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='contexttype').drop(op.get_bind(), checkfirst=True)
    sa.Enum(name='accounttype').drop(op.get_bind(), checkfirst=True)
