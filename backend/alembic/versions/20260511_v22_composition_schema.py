"""v2.2 composition layer schema

Adds the routing + composition fields required by Detection Algorithm v2.2
(Composition Layer). Backfills outputClass from existing commitment type so the
default GET filter (output_class = user_commitment) narrows the dashboard queue
without losing history.

- commitments: outputClass, compositionOrigin, atomicRecord, compositionMetadata,
  counterpartyName, counterpartyEmailOrDomain, counterpartyKind (+ 2 indexes)
- commitmenteventtype enum: 7 new values
- llm_description_cache table (SHA-256 keyed, 24h TTL applied at read time)

Backfill rules (existing rows):
  type in (standard, response, meeting_prep)         -> user_commitment
  type in (received, dependency, follow_up_pending)  -> counterparty_commitment
  type == closure_event                              -> context_event
  type == conditional                                -> deferred_intent
  type == constraint                                 -> context_event (flagged for
      manual review; v2.2 attaches new constraints as metadata, but legacy rows
      have nothing to attach to).

Revision ID: 2f4a8b6c9d11
Revises: e2f3a4b5c6d7
Create Date: 2026-05-11

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = '2f4a8b6c9d11'
down_revision = 'e2f3a4b5c6d7'
branch_labels = None
depends_on = None


OUTPUT_CLASS_ENUM = sa.Enum(
    'user_commitment',
    'counterparty_commitment',
    'context_event',
    'deferred_intent',
    name='outputclass',
)

COMPOSITION_ORIGIN_ENUM = sa.Enum(
    'single_atomic',
    'composed',
    'manual_merge',
    name='compositionorigin',
)

COUNTERPARTY_KIND_ENUM = sa.Enum(
    'external',
    'internal',
    'sentinel',
    name='counterpartykind',
)

NEW_EVENT_TYPES = (
    'composition_decision',
    'composition_composed',
    'composition_split',
    'composition_manual_merge',
    'composition_description_fallback',
    'constraint_orphan_discarded',
    'classifier_invalid_output_class',
)


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === Enums ===
    OUTPUT_CLASS_ENUM.create(bind, checkfirst=True)
    COMPOSITION_ORIGIN_ENUM.create(bind, checkfirst=True)
    COUNTERPARTY_KIND_ENUM.create(bind, checkfirst=True)

    # commitmenteventtype: extend in place (Postgres ALTER TYPE ADD VALUE).
    # Each ALTER TYPE ADD VALUE must run outside a transaction in older PG, but
    # since alembic 1.x runs autocommit when emit_warnings=True is not set, we
    # use IF NOT EXISTS to make this idempotent on re-run.
    for v in NEW_EVENT_TYPES:
        op.execute(f"ALTER TYPE commitmenteventtype ADD VALUE IF NOT EXISTS '{v}'")

    # === commitments: new columns ===
    # outputClass starts nullable so backfill can populate it; we tighten to
    # NOT NULL at the end of upgrade().
    op.add_column(
        'commitments',
        sa.Column(
            'outputClass',
            OUTPUT_CLASS_ENUM,
            nullable=True,
        ),
    )
    op.add_column(
        'commitments',
        sa.Column(
            'compositionOrigin',
            COMPOSITION_ORIGIN_ENUM,
            nullable=False,
            server_default='single_atomic',
        ),
    )
    op.add_column('commitments', sa.Column('atomicRecord', postgresql.JSONB(), nullable=True))
    op.add_column('commitments', sa.Column('compositionMetadata', postgresql.JSONB(), nullable=True))
    op.add_column('commitments', sa.Column('counterpartyName', sa.String(), nullable=True))
    op.add_column('commitments', sa.Column('counterpartyEmailOrDomain', sa.String(), nullable=True))
    op.add_column(
        'commitments',
        sa.Column('counterpartyKind', COUNTERPARTY_KIND_ENUM, nullable=True),
    )

    # === Backfill outputClass from existing type ===
    op.execute("""
        UPDATE commitments
        SET "outputClass" = CASE
            WHEN type IN ('standard', 'response', 'meeting_prep') THEN 'user_commitment'::outputclass
            WHEN type IN ('received', 'dependency', 'follow_up_pending') THEN 'counterparty_commitment'::outputclass
            WHEN type = 'closure_event' THEN 'context_event'::outputclass
            WHEN type = 'conditional' THEN 'deferred_intent'::outputclass
            WHEN type = 'constraint' THEN 'context_event'::outputclass
            ELSE 'user_commitment'::outputclass
        END
        WHERE "outputClass" IS NULL
    """)

    # Flag legacy constraint rows for manual review (cheap nice-to-have so a
    # human can later decide which atomic each one should attach to).
    op.execute("""
        UPDATE commitments
        SET flags = COALESCE(flags, '[]'::jsonb) || '["v22_legacy_constraint_review"]'::jsonb
        WHERE type = 'constraint'
    """)

    # Tighten outputClass to NOT NULL now that every row has a value.
    op.alter_column('commitments', 'outputClass', nullable=False)

    # === Indexes ===
    if not _has_index(insp, 'commitments', 'idx_commitment_output_class'):
        op.create_index(
            'idx_commitment_output_class',
            'commitments',
            ['userId', 'outputClass', 'status'],
            unique=False,
        )
    if not _has_index(insp, 'commitments', 'idx_commitment_merge_lookup'):
        op.create_index(
            'idx_commitment_merge_lookup',
            'commitments',
            ['userId', 'sourceId', 'counterpartyEmailOrDomain'],
            unique=False,
        )

    # === llm_description_cache table ===
    insp = inspect(bind)
    if 'llm_description_cache' not in insp.get_table_names():
        op.create_table(
            'llm_description_cache',
            sa.Column('key', sa.String(length=64), primary_key=True),
            sa.Column('response', sa.Text(), nullable=False),
            sa.Column('modelName', sa.String(length=80), nullable=True),
            sa.Column('promptVersion', sa.String(length=40), nullable=True),
            sa.Column(
                'createdAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
        )
        op.create_index('idx_description_cache_created', 'llm_description_cache', ['createdAt'])


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === llm_description_cache ===
    if 'llm_description_cache' in insp.get_table_names():
        if _has_index(insp, 'llm_description_cache', 'idx_description_cache_created'):
            op.drop_index('idx_description_cache_created', table_name='llm_description_cache')
        op.drop_table('llm_description_cache')

    # === commitments indexes ===
    if _has_index(insp, 'commitments', 'idx_commitment_merge_lookup'):
        op.drop_index('idx_commitment_merge_lookup', table_name='commitments')
    if _has_index(insp, 'commitments', 'idx_commitment_output_class'):
        op.drop_index('idx_commitment_output_class', table_name='commitments')

    # === commitments columns ===
    op.drop_column('commitments', 'counterpartyKind')
    op.drop_column('commitments', 'counterpartyEmailOrDomain')
    op.drop_column('commitments', 'counterpartyName')
    op.drop_column('commitments', 'compositionMetadata')
    op.drop_column('commitments', 'atomicRecord')
    op.drop_column('commitments', 'compositionOrigin')
    op.drop_column('commitments', 'outputClass')

    # === Enums ===
    # New CommitmentEventType values are not removable in Postgres without
    # rebuilding the enum; leave them in place. Harmless for downgrade.
    COUNTERPARTY_KIND_ENUM.drop(bind, checkfirst=True)
    COMPOSITION_ORIGIN_ENUM.drop(bind, checkfirst=True)
    OUTPUT_CLASS_ENUM.drop(bind, checkfirst=True)
