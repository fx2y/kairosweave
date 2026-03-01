"""fact plane: fact_status enum + fact table with temporal/fts/emb

Revision ID: 20260301_0005
Revises: 20260301_0004
Create Date: 2026-03-01 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260301_0005"
down_revision = "20260301_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ST302: idempotent enum creation
    op.execute(
        """
        DO $$ BEGIN
          CREATE TYPE fact_status AS ENUM (
            'canonical','superseded','corroborated','contradicted','synthesized','raw'
          );
        EXCEPTION WHEN duplicate_object THEN NULL; END $$
        """
    )

    # ST303: fact core table
    op.create_table(
        "fact",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("assertion", sa.Text(), nullable=False),
        sa.Column("norm_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                "canonical",
                "superseded",
                "corroborated",
                "contradicted",
                "synthesized",
                "raw",
                name="fact_status",
                create_type=False,
            ),
            nullable=False,
            server_default="raw",
        ),
        sa.Column("valid_range", postgresql.TSTZRANGE(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "source_run_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column(
            "entity_ids",
            postgresql.ARRAY(postgresql.UUID(as_uuid=True)),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "fts",
            sa.Computed(
                "to_tsvector('english', coalesce(assertion, ''))",
                persisted=True,
            ),
            type_=postgresql.TSVECTOR(),
            nullable=True,
        ),
        sa.Column("emb", postgresql.ARRAY(sa.Float()), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_fact"),
    )

    # N211/ST303: unique idempotency key (source_run_id, norm_hash)
    op.create_index(
        "fact_uq_src_hash",
        "fact",
        ["source_run_id", "norm_hash"],
        unique=True,
    )
    # GiST index for valid_range temporal queries (@> operator)
    op.create_index(
        "fact_time_gist",
        "fact",
        ["valid_range"],
        postgresql_using="gist",
    )
    # GIN index for full-text search
    op.create_index(
        "fact_fts_gin",
        "fact",
        ["fts"],
        postgresql_using="gin",
    )
    # btree on status for filter queries
    op.create_index("ix_fact_status", "fact", ["status"])


def downgrade() -> None:
    op.drop_index("ix_fact_status", table_name="fact")
    op.drop_index("fact_fts_gin", table_name="fact")
    op.drop_index("fact_time_gist", table_name="fact")
    op.drop_index("fact_uq_src_hash", table_name="fact")
    op.drop_table("fact")
    op.execute("DROP TYPE IF EXISTS fact_status")
