"""Feedback tracker: comments, attachments and the activity log.

feedback_comments     a simple thread per ticket
feedback_attachments  images / videos; bytes live in FEEDBACK_UPLOAD_DIR (storageKey)
feedback_events       every change with who / when (status, fields, cases, files)

Revision ID: d9a2b3c4e5f6
Revises: c8f1e2a3b4d5
Create Date: 2026-10-22

"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = 'd9a2b3c4e5f6'
down_revision = 'c8f1e2a3b4d5'
branch_labels = None
depends_on = None


def _fk_feedback():
    return sa.ForeignKey('suggestion_feedback.id', ondelete='CASCADE')


def upgrade() -> None:
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        'feedback_comments',
        sa.Column('id', uuid, primary_key=True),
        sa.Column('feedbackId', uuid, _fk_feedback(), nullable=False),
        sa.Column('authorId', uuid, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_feedback_comments_feedback', 'feedback_comments', ['feedbackId', 'createdAt'])
    op.create_table(
        'feedback_attachments',
        sa.Column('id', uuid, primary_key=True),
        sa.Column('feedbackId', uuid, _fk_feedback(), nullable=False),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('filename', sa.String(255), nullable=False),
        sa.Column('mimeType', sa.String(100), nullable=False),
        sa.Column('sizeBytes', sa.BigInteger(), nullable=False),
        sa.Column('storageKey', sa.String(255), nullable=False),
        sa.Column('uploadedBy', uuid, sa.ForeignKey('users.id', ondelete='SET NULL'), nullable=True),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_feedback_attachments_feedback', 'feedback_attachments', ['feedbackId'])
    op.create_table(
        'feedback_events',
        sa.Column('id', uuid, primary_key=True),
        sa.Column('feedbackId', uuid, _fk_feedback(), nullable=False),
        sa.Column('actor', sa.String(), nullable=True),
        sa.Column('kind', sa.String(30), nullable=False),
        sa.Column('fromValue', sa.Text(), nullable=True),
        sa.Column('toValue', sa.Text(), nullable=True),
        sa.Column('createdAt', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_feedback_events_feedback', 'feedback_events', ['feedbackId', 'createdAt'])


def downgrade() -> None:
    op.drop_table('feedback_events')
    op.drop_table('feedback_attachments')
    op.drop_table('feedback_comments')
