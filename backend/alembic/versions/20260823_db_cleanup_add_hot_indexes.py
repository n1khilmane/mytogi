"""DB cleanup (rollout 03): add missing hot indexes + converge schema drift.

emails_processed(userId, threadId) — filtered by the seal/generate follow-up
beat tasks (every 60s) and the kill filter, previously unindexed.
subtasks(taskId) — FK with no index (cascade deletes + joins).

Also converges two drifts between chain-built and create_all-built databases
(the models are the source of truth): the contexts.softLinkedFromId FK the
chain never created, and commitments.dateSource width 20 → 50.

Revision ID: f1a2b3c4d5e6
Revises: e0f1a2b3c4d5
Create Date: 2026-08-23

"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect as sa_inspect

revision = 'f1a2b3c4d5e6'
down_revision = 'e0f1a2b3c4d5'
branch_labels = None
depends_on = None


def _index_exists(name: str) -> bool:
    result = op.get_bind().execute(sa.text(
        "SELECT 1 FROM pg_indexes WHERE indexname = :name"
    ), {"name": name})
    return result.fetchone() is not None


def upgrade() -> None:
    if not _index_exists('idx_email_user_thread'):
        op.create_index('idx_email_user_thread', 'emails_processed', ['userId', 'threadId'])
    if not _index_exists('idx_subtask_task'):
        op.create_index('idx_subtask_task', 'subtasks', ['taskId'])

    insp = sa_inspect(op.get_bind())
    fk_columns = {tuple(fk['constrained_columns']) for fk in insp.get_foreign_keys('contexts')}
    if ('softLinkedFromId',) not in fk_columns:
        op.create_foreign_key(
            'contexts_softLinkedFromId_fkey', 'contexts', 'contexts',
            ['softLinkedFromId'], ['id'], ondelete='SET NULL',
        )

    date_source = next((c for c in insp.get_columns('commitments') if c['name'] == 'dateSource'), None)
    if date_source is not None and getattr(date_source['type'], 'length', None) == 20:
        op.alter_column('commitments', 'dateSource', existing_type=sa.String(20),
                        type_=sa.String(50), existing_nullable=True)


def downgrade() -> None:
    if _index_exists('idx_subtask_task'):
        op.drop_index('idx_subtask_task', table_name='subtasks')
    if _index_exists('idx_email_user_thread'):
        op.drop_index('idx_email_user_thread', table_name='emails_processed')
