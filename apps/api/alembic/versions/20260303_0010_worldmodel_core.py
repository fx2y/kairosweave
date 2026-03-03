"""worldmodel core schema for Cycle-6 (N-C6-DB / T6.1-T6.2).

Adds append-only world-model persistence:
  - world_snapshot: deterministic graph snapshots (hash keyed)
  - world_edge: materialized adjacency edges per snapshot
  - node_embed: structural embeddings with HNSW ANN index
  - trace_precedent: immutable precedent set at decision-time
  - trace_outcome: observed outcomes linked to trace/facts
  - world_eval_scoreboard: offline eval aggregates by snapshot

Revision ID: 20260303_0010
Revises: 20260302_0009
Create Date: 2026-03-03 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "20260303_0010"
down_revision = "20260302_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "world_snapshot",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("graph_hash", sa.Text(), nullable=False),
        sa.Column("node_count", sa.Integer(), nullable=False),
        sa.Column("edge_count", sa.Integer(), nullable=False),
        sa.Column("config_hash", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("graph_hash", name="uq_world_snapshot_graph_hash"),
    )
    op.create_index("ix_world_snapshot_created_at", "world_snapshot", ["created_at"])

    op.create_table(
        "world_edge",
        sa.Column(
            "snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "world_snapshot.id",
                ondelete="CASCADE",
                name="fk_world_edge_snapshot_id_world_snapshot",
            ),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("src_type", sa.Text(), primary_key=True, nullable=False),
        sa.Column("src_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("dst_type", sa.Text(), primary_key=True, nullable=False),
        sa.Column("dst_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.CheckConstraint("weight > 0", name="ck_world_edge_weight_pos"),
    )
    op.create_index(
        "ix_world_edge_snapshot_src",
        "world_edge",
        ["snapshot_id", "src_type", "src_id"],
    )
    op.create_index(
        "ix_world_edge_snapshot_dst",
        "world_edge",
        ["snapshot_id", "dst_type", "dst_id"],
    )

    op.create_table(
        "node_embed",
        sa.Column("node_type", sa.Text(), primary_key=True, nullable=False),
        sa.Column("node_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "world_snapshot.id",
                ondelete="CASCADE",
                name="fk_node_embed_snapshot_id_world_snapshot",
            ),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("emb", Vector(128), nullable=False),
        sa.Column("config_hash", sa.Text(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_node_embed_snapshot_node",
        "node_embed",
        ["snapshot_id", "node_type", "node_id"],
    )
    op.create_index(
        "node_embed_hnsw",
        "node_embed",
        ["emb"],
        postgresql_using="hnsw",
        postgresql_ops={"emb": "vector_l2_ops"},
    )

    op.create_table(
        "trace_precedent",
        sa.Column(
            "trace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_precedent_trace_id_trace"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), primary_key=True, nullable=False),
        sa.Column("ord", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "world_snapshot.id",
                ondelete="CASCADE",
                name="fk_trace_precedent_snapshot_id_world_snapshot",
            ),
            nullable=False,
        ),
        sa.Column("node_type", sa.Text(), nullable=False),
        sa.Column("node_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_trace_precedent_lookup",
        "trace_precedent",
        ["trace_id", "as_of"],
    )

    op.create_table(
        "trace_outcome",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "trace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_outcome_trace_id_trace"),
            nullable=False,
        ),
        sa.Column("metric", sa.Text(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "linked_fact_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "fact.id", ondelete="SET NULL", name="fk_trace_outcome_linked_fact_id_fact"
            ),
            nullable=True,
        ),
        sa.Column("meta", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("metric <> ''", name="ck_trace_outcome_metric_nonempty"),
    )
    op.create_index(
        "ix_trace_outcome_trace_metric_ts",
        "trace_outcome",
        ["trace_id", "metric", "observed_at"],
    )
    op.create_index("ix_trace_outcome_fact", "trace_outcome", ["linked_fact_id"])

    op.create_table(
        "world_eval_scoreboard",
        sa.Column(
            "snapshot_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "world_snapshot.id",
                ondelete="CASCADE",
                name="fk_world_eval_scoreboard_snapshot_id_world_snapshot",
            ),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "evaluated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("case_count", sa.Integer(), nullable=False),
        sa.Column("hit_at_10", sa.Float(), nullable=False),
        sa.Column("avg_lift", sa.Float(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_world_eval_scoreboard_evaluated_at",
        "world_eval_scoreboard",
        ["evaluated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_world_eval_scoreboard_evaluated_at", table_name="world_eval_scoreboard")
    op.drop_table("world_eval_scoreboard")

    op.drop_index("ix_trace_outcome_fact", table_name="trace_outcome")
    op.drop_index("ix_trace_outcome_trace_metric_ts", table_name="trace_outcome")
    op.drop_table("trace_outcome")

    op.drop_index("ix_trace_precedent_lookup", table_name="trace_precedent")
    op.drop_table("trace_precedent")

    op.drop_index("node_embed_hnsw", table_name="node_embed")
    op.drop_index("ix_node_embed_snapshot_node", table_name="node_embed")
    op.drop_table("node_embed")

    op.drop_index("ix_world_edge_snapshot_dst", table_name="world_edge")
    op.drop_index("ix_world_edge_snapshot_src", table_name="world_edge")
    op.drop_table("world_edge")

    op.drop_index("ix_world_snapshot_created_at", table_name="world_snapshot")
    op.drop_table("world_snapshot")
