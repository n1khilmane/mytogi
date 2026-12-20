"""DB cleanup (rollout 03): drop dead columns.

Priority-scoring columns (feature removed; manual agenda ordering replaced it),
never-populated legacy bridge columns, and write-only audit columns with no
reader. All dropped columns are nullable; downgrade recreates them nullable
with no data restore (repo pattern).

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-08-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects import postgresql

revision = 'd9e0f1a2b3c4'
down_revision = 'c8d9e0f1a2b3'
branch_labels = None
depends_on = None

# (table, column, type for downgrade recreation)
_DROPS = [
    ('tasks', 'priorityLevel', postgresql.ENUM('P0', 'P1', 'P2', 'P3', 'P4', name='prioritylevel', create_type=False)),
    ('tasks', 'urgencyScore', sa.Integer()),
    ('tasks', 'importanceScore', sa.Integer()),
    ('tasks', 'priorityExplanation', sa.Text()),
    ('tasks', 'signalIds', postgresql.JSONB()),
    ('commitments', 'priorityScore', sa.Float()),
    ('commitments', 'priorityJustification', postgresql.JSONB()),
    ('commitments', 'timeDecayMultiplier', sa.Float()),
    ('commitments', 'finalScore', sa.Float()),
    ('commitments', 'scoreStaleness', sa.DateTime(timezone=True)),
    ('commitments', 'trajectoryScore', sa.Integer()),
    ('commitments', 'penaltyScore', sa.Integer()),
    ('commitments', 'legacySuggestionId', postgresql.UUID(as_uuid=True)),
    ('commitments', 'legacyTaskId', postgresql.UUID(as_uuid=True)),
    ('contexts', 'legacyDealContextId', postgresql.UUID(as_uuid=True)),
    ('person_entities', 'legacyContactId', postgresql.UUID(as_uuid=True)),
    ('deal_contexts', 'probability', sa.Float()),
    ('emails_processed', 'commitmentIds', postgresql.JSONB()),
    ('meetings_processed', 'commitmentIds', postgresql.JSONB()),
    ('user_org_charts', 'sourceContent', sa.Text()),
]

_INDEX_DROPS = [
    ('idx_task_priority_level', 'tasks'),
    ('idx_commitment_final_score', 'commitments'),
    ('idx_commitment_legacy_suggestion', 'commitments'),
]


def _has_column(insp, table: str, column: str) -> bool:
    return any(c['name'] == column for c in insp.get_columns(table))


def _index_exists(name: str) -> bool:
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_indexes WHERE indexname = :name"
    ), {"name": name})
    return result.fetchone() is not None


def upgrade() -> None:
    insp = sa_inspect(op.get_bind())
    for name, table in _INDEX_DROPS:
        if _index_exists(name):
            op.drop_index(name, table_name=table)
    for table, column, _type in _DROPS:
        if _has_column(insp, table, column):
            op.drop_column(table, column)


def downgrade() -> None:
    insp = sa_inspect(op.get_bind())
    for table, column, col_type in reversed(_DROPS):
        if not _has_column(insp, table, column):
            op.add_column(table, sa.Column(column, col_type, nullable=True))
    if not _index_exists('idx_task_priority_level'):
        op.create_index('idx_task_priority_level', 'tasks', ['priorityLevel'])
    if not _index_exists('idx_commitment_final_score'):
        op.create_index('idx_commitment_final_score', 'commitments', ['finalScore'])
    if not _index_exists('idx_commitment_legacy_suggestion'):
        op.create_index('idx_commitment_legacy_suggestion', 'commitments', ['legacySuggestionId'])
