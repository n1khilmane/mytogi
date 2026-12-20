"""Unique index on lower(users.email) (security audit: case-variant accounts).

Login, register and Google sign-in now compare canonical (lowercased) emails. This index makes
the database refuse a second account that differs only by case, e.g. `Alice@corp.com` next to
`alice@corp.com`, which previously passed an email-based team check.

Existing mixed-case emails are lowercased first. If two accounts already collide, the upgrade
stops with the offending count so they can be merged by hand; it never deletes or merges users.

Revision ID: 5ec1a7e00a01
Revises: e5a6b7c8d9f0
Create Date: 2026-10-30

"""
import sqlalchemy as sa

from alembic import op

revision = '5ec1a7e00a01'
down_revision = 'e5a6b7c8d9f0'
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    dupes = conn.execute(sa.text(
        "SELECT count(*) FROM (SELECT lower(trim(email)) FROM users GROUP BY 1 HAVING count(*) > 1) d"
    )).scalar()
    if dupes:
        raise RuntimeError(
            f"{dupes} email(s) exist in more than one case variant; merge those users before upgrading"
        )
    conn.execute(sa.text("UPDATE users SET email = lower(trim(email)) WHERE email <> lower(trim(email))"))
    op.create_index('uq_users_email_lower', 'users', [sa.text('lower(email)')], unique=True)


def downgrade() -> None:
    op.drop_index('uq_users_email_lower', table_name='users')
