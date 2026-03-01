"""mention: add unique constraint on (content_id, entity_id, span_start, span_end)

Revision ID: 20260301_0003
Revises: 20260228_0002
Create Date: 2026-03-01 00:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "20260301_0003"
down_revision = "20260228_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_mention_span",
        "mention",
        ["content_id", "entity_id", "span_start", "span_end"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_mention_span", "mention", type_="unique")
