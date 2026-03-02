"""trace plane: auxiliary tables (C4/N-C4-DB-MIG P02).

Tables:
  - trace_step: cached replay step projections (group of events per started/completed pair)
  - policy_version: versioned policy schemas (payload contracts per kind@vN)
  - approval: separate append-only approval envelope (approver + decision + reason)
  - write_event_link: links write events to external resource identifiers
  - audit_packet_cache: cached audit packets keyed by (trace_id, view_ver)

Revision ID: 20260302_0009
Revises: 20260302_0008
Create Date: 2026-03-02 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260302_0009"
down_revision = "20260302_0008"
branch_labels = None
depends_on = None

_APPROVAL_DECISIONS = ("approved", "denied")


def upgrade() -> None:
    # trace_step: materialized replay step cache (pure-fn output; computed from events)
    op.create_table(
        "trace_step",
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
            sa.ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_step_trace_id_trace"),
            nullable=False,
        ),
        sa.Column("ord", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("seq_from", sa.BigInteger(), nullable=False),
        sa.Column("seq_to", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("trace_id", "ord", name="uq_trace_step_trace_ord"),
    )
    op.create_index("ix_trace_step_trace_id", "trace_step", ["trace_id"])

    # policy_version: frozen payload schema contracts per (policy_id, ver)
    op.create_table(
        "policy_version",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("policy_id", sa.Text(), nullable=False),
        sa.Column("ver", sa.BigInteger(), nullable=False),
        sa.Column(
            "schema",
            postgresql.JSONB(),
            nullable=False,
            server_default="{}",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.UniqueConstraint("policy_id", "ver", name="uq_policy_version_policy_id_ver"),
    )
    op.create_index("ix_policy_version_policy_id", "policy_version", ["policy_id"])

    # approval: separate append-only approval entity (C4 §5 / N-C4-DOM-APP)
    op.create_table(
        "approval",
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
            sa.ForeignKey("trace.id", ondelete="CASCADE", name="fk_approval_trace_id_trace"),
            nullable=False,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approver_entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("decision", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.CheckConstraint(
            f"decision IS NULL OR decision IN {_APPROVAL_DECISIONS!r}",
            name="ck_approval_decision",
        ),
    )
    op.create_index(
        "ix_approval_trace_id_requested_at",
        "approval",
        ["trace_id", "requested_at"],
    )

    # write_event_link: links trace_event write entries to external resource identifiers
    op.create_table(
        "write_event_link",
        sa.Column(
            "trace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "trace.id", ondelete="CASCADE", name="fk_write_event_link_trace_id_trace"
            ),
            nullable=False,
        ),
        sa.Column("event_seq", sa.BigInteger(), nullable=False),
        sa.Column("resource_kind", sa.Text(), nullable=False),
        sa.Column("resource_id", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("trace_id", "event_seq", name="pk_write_event_link"),
        sa.ForeignKeyConstraint(
            ["trace_id", "event_seq"],
            ["trace_event.trace_id", "trace_event.seq"],
            ondelete="CASCADE",
            name="fk_write_event_link_event",
        ),
    )

    # audit_packet_cache: deterministic audit snapshots keyed by (trace_id, view_ver)
    op.create_table(
        "audit_packet_cache",
        sa.Column(
            "trace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey(
                "trace.id",
                ondelete="CASCADE",
                name="fk_audit_packet_cache_trace_id_trace",
            ),
            nullable=False,
        ),
        sa.Column("view_ver", sa.Integer(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("packet", postgresql.JSONB(), nullable=False),
        sa.Column(
            "cached_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("trace_id", "view_ver", name="pk_audit_packet_cache"),
    )


def downgrade() -> None:
    op.drop_table("audit_packet_cache")
    op.drop_table("write_event_link")
    op.drop_index("ix_approval_trace_id_requested_at", table_name="approval")
    op.drop_table("approval")
    op.drop_index("ix_policy_version_policy_id", table_name="policy_version")
    op.drop_table("policy_version")
    op.drop_index("ix_trace_step_trace_id", table_name="trace_step")
    op.drop_table("trace_step")
