"""trace plane: trace header + trace_event ledger (C4/N-C4-DB-MIG).

Invariants:
  - trace is append-only; deletes forbidden (app-level constraint)
  - trace_event.seq monotonically increasing per trace (MAX+1 via row-lock)
  - unique(trace_id, idempotency_key) enforces exactly-once semantics
  - payload stored as JSONB (C11); GIN index for payload queries

Revision ID: 20260302_0008
Revises: 20260302_0007
Create Date: 2026-03-02 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260302_0008"
down_revision = "20260302_0007"
branch_labels = None
depends_on = None

_TRACE_STATUS_VALUES = ("running", "completed", "failed", "cancelled")


def upgrade() -> None:
    # trace: immutable header; extended only via trace_event appends
    op.create_table(
        "trace",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("traceparent", sa.Text(), nullable=True),
        sa.Column("actor_entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("policy_id", sa.Text(), nullable=False),
        sa.Column("policy_ver", sa.BigInteger(), nullable=False),
        sa.Column("context_bundle_hash", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="running"),
        sa.CheckConstraint(
            f"status IN {_TRACE_STATUS_VALUES!r}",
            name="ck_trace_status",
        ),
    )
    op.create_index("ix_trace_policy_id", "trace", ["policy_id"])

    # trace_event: append-only ordered ledger; seq monotonic per trace
    op.create_table(
        "trace_event",
        sa.Column(
            "trace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_event_trace_id_trace"),
            nullable=False,
        ),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column(
            "ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.PrimaryKeyConstraint("trace_id", "seq", name="pk_trace_event"),
        sa.UniqueConstraint("trace_id", "idempotency_key", name="uq_trace_event_ikey"),
    )
    op.create_index("ix_trace_event_trace_id_ts", "trace_event", ["trace_id", "ts"])
    op.create_index("ix_trace_event_kind", "trace_event", ["kind"])
    op.create_index(
        "ix_trace_event_payload_gin",
        "trace_event",
        ["payload"],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_trace_event_payload_gin", table_name="trace_event")
    op.drop_index("ix_trace_event_kind", table_name="trace_event")
    op.drop_index("ix_trace_event_trace_id_ts", table_name="trace_event")
    op.drop_table("trace_event")
    op.drop_index("ix_trace_policy_id", table_name="trace")
    op.drop_table("trace")
