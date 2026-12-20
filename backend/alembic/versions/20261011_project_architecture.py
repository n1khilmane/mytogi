"""Project Architecture P1: initiatives table, person fields, commitment
ownership/classification fields, architecture_history table.

Purely additive: new tables, every added column is nullable with no default, no
existing column is altered, no backfill. Nothing in the live pipeline reads or writes these yet, so the
migration is safe to apply ahead of any feature code and to roll back.

Revision ID: d4e5f6a7b8c9
Revises: e5a1c7d93b20
Create Date: 2026-10-11

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'd4e5f6a7b8c9'
down_revision = 'e5a1c7d93b20'
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
JSONB = postgresql.JSONB()
TS = sa.DateTime(timezone=True)

PERSON_COLUMNS = [
    ('roleTitle', sa.String()),
    ('team', sa.String(40)),
    ('territory', JSONB),
    ('responsibilities', sa.Text()),
    ('responsibilitiesSource', sa.String(20)),
    ('isInternal', sa.Boolean()),
]

COMMITMENT_COLUMNS = [
    ('owedToTeam', sa.String(40)),
    ('owedToOrg', sa.String()),
    ('requestedBySelf', sa.Boolean()),
    ('domain', sa.String(60)),
    ('domainSubtype', sa.String(60)),
    ('layer', sa.String(20)),
    ('mode', sa.String(20)),
    ('classificationOtherReasons', JSONB),
    ('classifiedAt', TS),
    ('classifierVersion', sa.String(40)),
]

# (table, column, referenced table)
FK_COLUMNS = [
    ('person_entities', 'reportsToPersonId', 'person_entities'),
    ('commitments', 'initiativeId', 'initiatives'),
    ('commitments', 'holderPersonId', 'person_entities'),
    ('commitments', 'owedToPersonId', 'person_entities'),
    ('commitments', 'requestedByPersonId', 'person_entities'),
    ('commitments', 'waitingOnCommitmentId', 'commitments'),
    ('commitments', 'parentCommitmentId', 'commitments'),
]

# Every new FK column is indexed: ON DELETE SET NULL would otherwise seq-scan the
# referencing table on each PersonEntity / Initiative / Commitment delete.
COMMITMENT_INDEXES = [
    ('idx_commitment_initiative', 'initiativeId'),
    ('idx_commitment_waiting_on', 'waitingOnCommitmentId'),
    ('idx_commitment_parent', 'parentCommitmentId'),
    ('idx_commitment_holder_person', 'holderPersonId'),
    ('idx_commitment_owed_to_person', 'owedToPersonId'),
    ('idx_commitment_requested_by_person', 'requestedByPersonId'),
]


def _fk_name(table: str, column: str) -> str:
    return f'fk_{table}_{column}'


def upgrade() -> None:
    # Fail fast instead of queueing behind live traffic for the FK/ALTER locks.
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.create_table(
        'initiatives',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('userId', UUID, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('initiativeType', sa.String(20), nullable=True),
        sa.Column('otherReason', sa.Text(), nullable=True),
        sa.Column('ownerPersonId', UUID, sa.ForeignKey('person_entities.id', ondelete='SET NULL'), nullable=True),
        sa.Column('ownerConfirmedAt', TS, nullable=True),
        sa.Column('status', sa.String(20), nullable=True),
        sa.Column('targetDate', TS, nullable=True),
        sa.Column('recurrence', sa.String(20), nullable=True),
        sa.Column('productLine', sa.String(40), nullable=True),
        sa.Column('country', sa.String(60), nullable=True),
        sa.Column('contextId', UUID, sa.ForeignKey('contexts.id', ondelete='SET NULL'), nullable=True),
        sa.Column('crmDealId', sa.String(), nullable=True),
        sa.Column('crmCompanyId', sa.String(), nullable=True),
        sa.Column('aliases', JSONB, nullable=True),
        sa.Column('relCompany', sa.String(), nullable=True),
        sa.Column('relContact', sa.String(), nullable=True),
        sa.Column('relProduct', sa.String(), nullable=True),
        sa.Column('relUseCase', sa.String(), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('seenAt', TS, nullable=True),
        sa.Column('createdAt', TS, nullable=False, server_default=sa.func.now()),
        sa.Column('updatedAt', TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_initiative_user', 'initiatives', ['userId'])
    op.create_index('idx_initiative_owner', 'initiatives', ['ownerPersonId'])
    op.create_index('idx_initiative_context', 'initiatives', ['contextId'])

    for name, type_ in PERSON_COLUMNS:
        op.add_column('person_entities', sa.Column(name, type_, nullable=True))
    for name, type_ in COMMITMENT_COLUMNS:
        op.add_column('commitments', sa.Column(name, type_, nullable=True))

    for table, column, ref in FK_COLUMNS:
        op.add_column(table, sa.Column(column, UUID, nullable=True))
        op.create_foreign_key(_fk_name(table, column), table, ref, [column], ['id'], ondelete='SET NULL')

    for index, column in COMMITMENT_INDEXES:
        op.create_index(index, 'commitments', [column])

    op.create_table(
        'architecture_history',
        sa.Column('id', UUID, primary_key=True),
        sa.Column('userId', UUID, sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('entityType', sa.String(20), nullable=False),
        sa.Column('entityId', UUID, nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('field', sa.String(60), nullable=True),
        sa.Column('oldValue', JSONB, nullable=True),
        sa.Column('newValue', JSONB, nullable=True),
        sa.Column('eventName', sa.String(20), nullable=True),
        sa.Column('actorType', sa.String(10), nullable=False),
        sa.Column('actorRef', sa.String(), nullable=True),
        sa.Column('payload', JSONB, nullable=True),
        sa.Column('occurredAt', TS, nullable=False, server_default=sa.func.now()),
        sa.Column('createdAt', TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_arch_history_entity', 'architecture_history', ['entityType', 'entityId', 'occurredAt'])
    op.create_index('idx_arch_history_user', 'architecture_history', ['userId'])
    # One "created" event per entity: overlapping shadow runs can't double-project.
    op.create_index(
        'uq_arch_history_created', 'architecture_history', ['entityType', 'entityId'], unique=True,
        postgresql_where=sa.text(""""kind" = 'event' AND "eventName" = 'created'"""),
    )
    op.create_index('idx_person_entity_reports_to', 'person_entities', ['reportsToPersonId'])


def downgrade() -> None:
    op.drop_index('idx_person_entity_reports_to', table_name='person_entities')
    op.drop_index('uq_arch_history_created', table_name='architecture_history')
    op.drop_index('idx_arch_history_user', table_name='architecture_history')
    op.drop_index('idx_arch_history_entity', table_name='architecture_history')
    op.drop_table('architecture_history')

    for index, _ in COMMITMENT_INDEXES:
        op.drop_index(index, table_name='commitments')

    for table, column, _ in reversed(FK_COLUMNS):
        op.drop_constraint(_fk_name(table, column), table, type_='foreignkey')
        op.drop_column(table, column)

    for name, _ in COMMITMENT_COLUMNS:
        op.drop_column('commitments', name)
    for name, _ in PERSON_COLUMNS:
        op.drop_column('person_entities', name)

    op.drop_table('initiatives')  # indexes go with it
