"""Suggestion expiry + email read-state tracking.

Adds:
- ai_suggestions: expiredAt, expiryReason
- emails_processed: isRead, readAt, lastReadCheckAt

Revision ID: 007_suggestion_expiry
Revises: 006_task_hierarchy
Create Date: 2026-04-18

"""
from alembic import op
import sqlalchemy as sa


revision = '007_suggestion_expiry'
down_revision = '006_task_hierarchy'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('ai_suggestions', sa.Column('expiredAt', sa.DateTime(timezone=True), nullable=True))
    op.add_column('ai_suggestions', sa.Column('expiryReason', sa.String(length=30), nullable=True))
    op.create_index('idx_suggestion_user_expired', 'ai_suggestions', ['userId', 'expiredAt'])

    op.add_column('emails_processed', sa.Column('isRead', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('emails_processed', sa.Column('readAt', sa.DateTime(timezone=True), nullable=True))
    op.add_column('emails_processed', sa.Column('lastReadCheckAt', sa.DateTime(timezone=True), nullable=True))
    op.create_index('idx_email_user_isread', 'emails_processed', ['userId', 'isRead'])


def downgrade() -> None:
    op.drop_index('idx_email_user_isread', table_name='emails_processed')
    op.drop_column('emails_processed', 'lastReadCheckAt')
    op.drop_column('emails_processed', 'readAt')
    op.drop_column('emails_processed', 'isRead')

    op.drop_index('idx_suggestion_user_expired', table_name='ai_suggestions')
    op.drop_column('ai_suggestions', 'expiryReason')
    op.drop_column('ai_suggestions', 'expiredAt')
