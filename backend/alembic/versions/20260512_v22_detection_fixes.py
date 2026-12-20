"""v2.2 detection fixes — user identity columns + sender_reply_history

Adds:
- User identity columns (displayName, nameVariations, emailAliases,
  organizationDomains) that anchor Gate 2 actor resolution.
- Sent-folder backfill state columns (sentBackfillStatus, sentBackfillCompletedAt).
- New sender_reply_history table (userId, senderDomain, lastRepliedAt,
  replyCount) keyed (userId, senderDomain) backing Pass 1 Rule 1h.

Data backfill: migrates user.settings["org_domains"] into
user.organizationDomains. Leaves the JSON key in place for the transition
window (gmail.py reads column first, then settings, then derives from
user.email).

Revision ID: a3e1c2d4b5f6
Revises: 2f4a8b6c9d11
Create Date: 2026-05-12
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql


revision = 'a3e1c2d4b5f6'
down_revision = '2f4a8b6c9d11'
branch_labels = None
depends_on = None


def _has_index(insp, table: str, index_name: str) -> bool:
    try:
        return any(i['name'] == index_name for i in insp.get_indexes(table))
    except Exception:
        return False


def _has_column(insp, table: str, column_name: str) -> bool:
    try:
        return any(c['name'] == column_name for c in insp.get_columns(table))
    except Exception:
        return False


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    # === users: identity columns ===
    if not _has_column(insp, 'users', 'displayName'):
        op.add_column('users', sa.Column('displayName', sa.String(), nullable=True))
    if not _has_column(insp, 'users', 'nameVariations'):
        op.add_column('users', sa.Column('nameVariations', postgresql.JSONB(), nullable=True))
    if not _has_column(insp, 'users', 'emailAliases'):
        op.add_column('users', sa.Column('emailAliases', postgresql.JSONB(), nullable=True))
    if not _has_column(insp, 'users', 'organizationDomains'):
        op.add_column('users', sa.Column('organizationDomains', postgresql.JSONB(), nullable=True))

    # === users: sent-folder backfill state ===
    if not _has_column(insp, 'users', 'sentBackfillStatus'):
        op.add_column('users', sa.Column('sentBackfillStatus', sa.String(length=20), nullable=True))
    if not _has_column(insp, 'users', 'sentBackfillCompletedAt'):
        op.add_column(
            'users',
            sa.Column('sentBackfillCompletedAt', postgresql.TIMESTAMP(timezone=True), nullable=True),
        )

    # === Backfill organizationDomains from settings JSON ===
    # settings is JSON (not JSONB). Cast to jsonb for ->> access, then to jsonb for the column.
    op.execute("""
        UPDATE users
        SET "organizationDomains" = (settings::jsonb -> 'org_domains')
        WHERE "organizationDomains" IS NULL
          AND settings IS NOT NULL
          AND (settings::jsonb ? 'org_domains')
    """)

    # === sender_reply_history table ===
    insp = inspect(bind)
    if 'sender_reply_history' not in insp.get_table_names():
        op.create_table(
            'sender_reply_history',
            sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column(
                'userId',
                postgresql.UUID(as_uuid=True),
                sa.ForeignKey('users.id', ondelete='CASCADE'),
                nullable=False,
            ),
            sa.Column('senderDomain', sa.String(), nullable=False),
            sa.Column(
                'firstRepliedAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column(
                'lastRepliedAt',
                postgresql.TIMESTAMP(timezone=True),
                nullable=False,
                server_default=sa.func.now(),
            ),
            sa.Column('replyCount', sa.Integer(), nullable=False, server_default='1'),
            sa.UniqueConstraint('userId', 'senderDomain', name='uq_sender_reply_user_domain'),
        )
        op.create_index(
            'idx_sender_reply_user_domain',
            'sender_reply_history',
            ['userId', 'senderDomain'],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)

    if 'sender_reply_history' in insp.get_table_names():
        if _has_index(insp, 'sender_reply_history', 'idx_sender_reply_user_domain'):
            op.drop_index('idx_sender_reply_user_domain', table_name='sender_reply_history')
        op.drop_table('sender_reply_history')

    if _has_column(insp, 'users', 'sentBackfillCompletedAt'):
        op.drop_column('users', 'sentBackfillCompletedAt')
    if _has_column(insp, 'users', 'sentBackfillStatus'):
        op.drop_column('users', 'sentBackfillStatus')
    if _has_column(insp, 'users', 'organizationDomains'):
        op.drop_column('users', 'organizationDomains')
    if _has_column(insp, 'users', 'emailAliases'):
        op.drop_column('users', 'emailAliases')
    if _has_column(insp, 'users', 'nameVariations'):
        op.drop_column('users', 'nameVariations')
    if _has_column(insp, 'users', 'displayName'):
        op.drop_column('users', 'displayName')
