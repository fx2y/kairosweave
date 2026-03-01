"""fact plane: fact_rel (append-only edges) + fact_evidence (span pointers)

Revision ID: 20260301_0006
Revises: 20260301_0005
Create Date: 2026-03-01 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260301_0006"
down_revision = "20260301_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ST304: append-only relation edges; rel vocab guarded by CHECK
    op.create_table(
        "fact_rel",
        sa.Column(
            "src",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_rel_src_fact"),
            nullable=False,
        ),
        sa.Column(
            "dst",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_rel_dst_fact"),
            nullable=False,
        ),
        sa.Column("rel", sa.Text(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("reason", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("src", "dst", "rel", name="pk_fact_rel"),
        sa.CheckConstraint(
            "rel IN ('supersedes','corroborates','contradicts','derived_from')",
            name="ck_fact_rel_rel",
        ),
    )

    # ST305: evidence span pointers; span stored as JSONB (C11); composite PK for dedupe
    op.create_table(
        "fact_evidence",
        sa.Column(
            "fact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_evidence_fact_id_fact"),
            nullable=False,
        ),
        sa.Column(
            "content_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("content.id", name="fk_fact_evidence_content_id_content"),
            nullable=True,
        ),
        sa.Column("span", postgresql.JSONB(), nullable=False),
        sa.Column("strength", sa.Float(), nullable=False, server_default="1.0"),
        sa.PrimaryKeyConstraint("fact_id", "content_id", "span", name="pk_fact_evidence"),
    )
    op.create_index("ix_fact_evidence_fact_id", "fact_evidence", ["fact_id"])
    op.create_index("ix_fact_evidence_content_id", "fact_evidence", ["content_id"])

    # ST306: temporal helpers (N222) — view + stable function using @> world-time semantics
    op.execute(
        """
        CREATE OR REPLACE VIEW fact_current AS
        SELECT * FROM fact WHERE valid_range @> now()
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION fact_asof(ts timestamptz)
        RETURNS SETOF fact AS $$
          SELECT * FROM fact WHERE valid_range @> ts;
        $$ LANGUAGE sql STABLE
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS fact_asof(timestamptz)")
    op.execute("DROP VIEW IF EXISTS fact_current")
    op.drop_index("ix_fact_evidence_content_id", table_name="fact_evidence")
    op.drop_index("ix_fact_evidence_fact_id", table_name="fact_evidence")
    op.drop_table("fact_evidence")
    op.drop_table("fact_rel")
