"""events: migrate payload from json to jsonb

Revision ID: 20260301_0004
Revises: 20260301_0003
Create Date: 2026-03-01 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260301_0004"
down_revision = "20260301_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "events",
        "payload",
        existing_type=sa.JSON(),
        type_=postgresql.JSONB(astext_type=sa.Text()),
        postgresql_using="payload::jsonb",
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "events",
        "payload",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        type_=sa.JSON(),
        postgresql_using="payload::json",
        existing_nullable=False,
    )
