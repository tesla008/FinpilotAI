"""add app_secrets table (server-generated JWT signing secret)

Revision ID: 9c4e2f7a1b3d
Revises: 7b3e5c9d1a42
Create Date: 2026-12-01

A plain CREATE TABLE with a string primary key — no named constraints, so it
behaves the same on SQLite and Postgres.
"""
import sqlalchemy as sa
from alembic import op

revision = "9c4e2f7a1b3d"
down_revision = "7b3e5c9d1a42"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_secrets",
        sa.Column("name", sa.String(length=64), primary_key=True),
        sa.Column("value", sa.String(length=255), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_secrets")
