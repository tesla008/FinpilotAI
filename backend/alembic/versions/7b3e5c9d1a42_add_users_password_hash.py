"""add users.password_hash for email sign-in

Revision ID: 7b3e5c9d1a42
Revises: 062ec468924f
Create Date: 2026-10-17

Nullable, so every existing row (Google accounts, demo guests) stays valid with
no backfill; a plain ADD COLUMN works on both SQLite and Postgres.
"""
import sqlalchemy as sa
from alembic import op

revision = "7b3e5c9d1a42"
down_revision = "062ec468924f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("password_hash")
