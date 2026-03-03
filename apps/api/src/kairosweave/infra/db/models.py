"""All SQLAlchemy ORM models for the spine schema."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from kairosweave.infra.db.base import Base
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BIGINT,
    TEXT,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy import (
    UUID as SAUUID,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSTZRANGE, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column


class EventRecord(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    stream: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ContentRecord(Base):
    __tablename__ = "content"

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    bytes: Mapped[int] = mapped_column(BIGINT, nullable=False)
    s3_key: Mapped[str] = mapped_column(TEXT, nullable=False)
    source: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    uri: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EntityRecord(Base):
    __tablename__ = "entity"

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    context: Mapped[str] = mapped_column(TEXT, nullable=False)
    type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    canonical_key: Mapped[str | None] = mapped_column(TEXT, nullable=True, unique=True)
    props: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EntityAliasRecord(Base):
    __tablename__ = "entity_alias"
    __table_args__ = (
        # ST11: GIN trigram index for fuzzy alias search (similarity operator)
        Index(
            "ix_entity_alias_alias_trgm",
            "alias",
            postgresql_using="gin",
            postgresql_ops={"alias": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("entity.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    alias: Mapped[str] = mapped_column(TEXT, nullable=False)


class EntityRedirectRecord(Base):
    __tablename__ = "entity_redirect"

    from_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True), ForeignKey("entity.id", ondelete="CASCADE"), primary_key=True
    )
    to_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("entity.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


class MentionRecord(Base):
    __tablename__ = "mention"
    __table_args__ = (
        # ST14: composite unique enables ON CONFLICT DO NOTHING upsert
        UniqueConstraint(
            "content_id", "entity_id", "span_start", "span_end", name="uq_mention_span"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    content_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("content.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entity_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("entity.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    span_start: Mapped[int] = mapped_column(Integer, nullable=False)
    span_end: Mapped[int] = mapped_column(Integer, nullable=False)
    surface: Mapped[str] = mapped_column(TEXT, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    method: Mapped[str] = mapped_column(String(64), nullable=False)


# ---------------------------------------------------------------------------
# Fact plane (N211/N212/N213)
# ---------------------------------------------------------------------------

_FACT_STATUS_ENUM = Enum(
    "canonical",
    "superseded",
    "corroborated",
    "contradicted",
    "synthesized",
    "raw",
    name="fact_status",
    create_type=False,  # enum created idempotently in migration
)


class FactRecord(Base):
    """Core temporal fact (N211/ST303). One row per asserted claim."""

    __tablename__ = "fact"
    __table_args__ = (
        # N211/ST303: idempotency key (source_run_id, norm_hash)
        Index("fact_uq_src_hash", "source_run_id", "norm_hash", unique=True),
        # GiST for valid_range @> queries (N222)
        Index("fact_time_gist", "valid_range", postgresql_using="gist"),
        # GIN for fts (N221)
        Index("fact_fts_gin", "fts", postgresql_using="gin"),
        # btree on status (N211/N2112)
        Index("ix_fact_status", "status"),
        # HNSW cosine index for sem channel (N511/D18); partial WHERE emb IS NOT NULL
        Index(
            "fact_emb_hnsw",
            "emb",
            postgresql_using="hnsw",
            postgresql_ops={"emb": "vector_cosine_ops"},
            postgresql_where=text("emb IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    assertion: Mapped[str] = mapped_column(TEXT, nullable=False)
    norm_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(_FACT_STATUS_ENUM, nullable=False, server_default="raw")
    valid_range: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    source_run_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, server_default="0.5")
    entity_ids: Mapped[list[UUID]] = mapped_column(
        ARRAY(SAUUID(as_uuid=True)), nullable=False, server_default="{}"
    )
    # GENERATED ALWAYS AS ... STORED; read-only from ORM perspective
    fts: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', coalesce(assertion, ''))", persisted=True),
        nullable=True,
    )
    # N511: vector(1536) wired via pgvector SA type; HNSW index in migration 0007
    emb: Mapped[list[float] | None] = mapped_column(Vector(1536), nullable=True)


class FactRelRecord(Base):
    """Append-only directed relation between facts (N212/ST304)."""

    __tablename__ = "fact_rel"
    __table_args__ = (
        CheckConstraint(
            "rel IN ('supersedes','corroborates','contradicts','derived_from')",
            name="ck_fact_rel_rel",
        ),
    )

    src: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_rel_src_fact"),
        primary_key=True,
        nullable=False,
    )
    dst: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_rel_dst_fact"),
        primary_key=True,
        nullable=False,
    )
    rel: Mapped[str] = mapped_column(TEXT, primary_key=True, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, server_default="1.0")
    reason: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class FactEvidenceRecord(Base):
    """Evidence span pointers from fact → content (N212/ST305)."""

    __tablename__ = "fact_evidence"
    __table_args__ = (
        Index("ix_fact_evidence_fact_id", "fact_id"),
        Index("ix_fact_evidence_content_id", "content_id"),
    )

    fact_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("fact.id", ondelete="CASCADE", name="fk_fact_evidence_fact_id_fact"),
        primary_key=True,
        nullable=False,
    )
    content_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("content.id", name="fk_fact_evidence_content_id_content"),
        primary_key=True,
        nullable=False,
    )
    span: Mapped[dict[str, Any]] = mapped_column(JSONB, primary_key=True, nullable=False)
    strength: Mapped[float] = mapped_column(Float, nullable=False, server_default="1.0")


# ---------------------------------------------------------------------------
# Trace plane (N-C4-DB-MODEL / Wave-2)
# ---------------------------------------------------------------------------

_TRACE_STATUS_VALUES = ("running", "completed", "failed", "cancelled")
_APPROVAL_DECISION_VALUES = ("approved", "denied")


class TraceRecord(Base):
    """Decision trace header – created once; extended via append-only trace_event (C4 §2)."""

    __tablename__ = "trace"
    __table_args__ = (
        CheckConstraint(
            f"status IN {_TRACE_STATUS_VALUES!r}",
            name="ck_trace_status",
        ),
        Index("ix_trace_policy_id", "policy_id"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    traceparent: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    actor_entity_id: Mapped[UUID | None] = mapped_column(SAUUID(as_uuid=True), nullable=True)
    policy_id: Mapped[str] = mapped_column(TEXT, nullable=False)
    policy_ver: Mapped[int] = mapped_column(BigInteger, nullable=False)
    context_bundle_hash: Mapped[str] = mapped_column(TEXT, nullable=False)
    status: Mapped[str] = mapped_column(TEXT, nullable=False, server_default="running")


class TraceEventRecord(Base):
    """Append-only trace event; seq monotonically increasing per trace (C4 §2)."""

    __tablename__ = "trace_event"
    __table_args__ = (
        UniqueConstraint("trace_id", "idempotency_key", name="uq_trace_event_ikey"),
        Index("ix_trace_event_trace_id_ts", "trace_id", "ts"),
        Index("ix_trace_event_kind", "kind"),
        Index("ix_trace_event_payload_gin", "payload", postgresql_using="gin"),
    )

    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_event_trace_id_trace"),
        primary_key=True,
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, nullable=False)
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    kind: Mapped[str] = mapped_column(TEXT, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(TEXT, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class TraceStepRecord(Base):
    """Materialized replay step cache (pure-fn group_steps output) (N-C4-SVC-REPLAY)."""

    __tablename__ = "trace_step"
    __table_args__ = (
        UniqueConstraint("trace_id", "ord", name="uq_trace_step_trace_ord"),
        Index("ix_trace_step_trace_id", "trace_id"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_step_trace_id_trace"),
        nullable=False,
    )
    ord: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(TEXT, nullable=False)
    seq_from: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq_to: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PolicyVersionRecord(Base):
    """Versioned policy schema contracts (N-C4-DOM-EVT; kind@vN allowlist)."""

    __tablename__ = "policy_version"
    __table_args__ = (
        UniqueConstraint("policy_id", "ver", name="uq_policy_version_policy_id_ver"),
        Index("ix_policy_version_policy_id", "policy_id"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    policy_id: Mapped[str] = mapped_column(TEXT, nullable=False)
    ver: Mapped[int] = mapped_column(BigInteger, nullable=False)
    schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ApprovalRecord(Base):
    """Separate approval envelope per exception lifecycle (C4 §5 / N-C4-DOM-APP)."""

    __tablename__ = "approval"
    __table_args__ = (
        CheckConstraint(
            f"decision IS NULL OR decision IN {_APPROVAL_DECISION_VALUES!r}",
            name="ck_approval_decision",
        ),
        Index("ix_approval_trace_id_requested_at", "trace_id", "requested_at"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_approval_trace_id_trace"),
        nullable=False,
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approver_entity_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), nullable=False)
    decision: Mapped[str | None] = mapped_column(TEXT, nullable=True)
    reason: Mapped[str | None] = mapped_column(TEXT, nullable=True)


class WriteEventLinkRecord(Base):
    """Links trace_event write entries to external resource identifiers (C4 §2)."""

    __tablename__ = "write_event_link"
    __table_args__ = (
        # composite FK to trace_event(trace_id, seq) for cascade delete; DDL-enforced
        sa.ForeignKeyConstraint(
            ["trace_id", "event_seq"],
            ["trace_event.trace_id", "trace_event.seq"],
            ondelete="CASCADE",
            name="fk_write_event_link_event",
        ),
    )

    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_write_event_link_trace_id_trace"),
        primary_key=True,
        nullable=False,
    )
    event_seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, nullable=False)
    resource_kind: Mapped[str] = mapped_column(TEXT, nullable=False)
    resource_id: Mapped[str] = mapped_column(TEXT, nullable=False)


class AuditPacketCacheRecord(Base):
    """Cached audit packets keyed by (trace_id, view_ver, as_of) (C4 §6 / N-C4-DOM-APP)."""

    __tablename__ = "audit_packet_cache"

    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey(
            "trace.id",
            ondelete="CASCADE",
            name="fk_audit_packet_cache_trace_id_trace",
        ),
        primary_key=True,
        nullable=False,
    )
    view_ver: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    as_of: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        primary_key=True,
        nullable=False,
    )
    packet: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    cached_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


# ---------------------------------------------------------------------------
# World-model plane (N-C6-DB / Wave-6)
# ---------------------------------------------------------------------------


class WorldSnapshotRecord(Base):
    """Immutable graph snapshot metadata for structural world-model builds."""

    __tablename__ = "world_snapshot"
    __table_args__ = (
        UniqueConstraint("graph_hash", name="uq_world_snapshot_graph_hash"),
        Index("ix_world_snapshot_created_at", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    graph_hash: Mapped[str] = mapped_column(TEXT, nullable=False)
    node_count: Mapped[int] = mapped_column(Integer, nullable=False)
    edge_count: Mapped[int] = mapped_column(Integer, nullable=False)
    config_hash: Mapped[str] = mapped_column(TEXT, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WorldEdgeRecord(Base):
    """Deterministic adjacency edges keyed by world snapshot id."""

    __tablename__ = "world_edge"
    __table_args__ = (
        CheckConstraint("weight > 0", name="ck_world_edge_weight_pos"),
        Index("ix_world_edge_snapshot_src", "snapshot_id", "src_type", "src_id"),
        Index("ix_world_edge_snapshot_dst", "snapshot_id", "dst_type", "dst_id"),
    )

    snapshot_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey(
            "world_snapshot.id",
            ondelete="CASCADE",
            name="fk_world_edge_snapshot_id_world_snapshot",
        ),
        primary_key=True,
        nullable=False,
    )
    src_type: Mapped[str] = mapped_column(TEXT, primary_key=True, nullable=False)
    src_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), primary_key=True, nullable=False)
    dst_type: Mapped[str] = mapped_column(TEXT, primary_key=True, nullable=False)
    dst_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), primary_key=True, nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, server_default="1.0")


class NodeEmbedRecord(Base):
    """Structural vector embeddings keyed by (node_type, node_id, snapshot_id)."""

    __tablename__ = "node_embed"
    __table_args__ = (
        Index("ix_node_embed_snapshot_node", "snapshot_id", "node_type", "node_id"),
        Index(
            "node_embed_hnsw",
            "emb",
            postgresql_using="hnsw",
            postgresql_ops={"emb": "vector_l2_ops"},
        ),
    )

    node_type: Mapped[str] = mapped_column(TEXT, primary_key=True, nullable=False)
    node_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), primary_key=True, nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey(
            "world_snapshot.id",
            ondelete="CASCADE",
            name="fk_node_embed_snapshot_id_world_snapshot",
        ),
        primary_key=True,
        nullable=False,
    )
    emb: Mapped[list[float]] = mapped_column(Vector(128), nullable=False)
    config_hash: Mapped[str] = mapped_column(TEXT, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TracePrecedentRecord(Base):
    """Immutable persisted precedent set for a trace at a concrete as_of instant."""

    __tablename__ = "trace_precedent"
    __table_args__ = (Index("ix_trace_precedent_lookup", "trace_id", "as_of"),)

    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_precedent_trace_id_trace"),
        primary_key=True,
        nullable=False,
    )
    as_of: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, nullable=False
    )
    ord: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey(
            "world_snapshot.id",
            ondelete="CASCADE",
            name="fk_trace_precedent_snapshot_id_world_snapshot",
        ),
        nullable=False,
    )
    node_type: Mapped[str] = mapped_column(TEXT, nullable=False)
    node_id: Mapped[UUID] = mapped_column(SAUUID(as_uuid=True), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TraceOutcomeRecord(Base):
    """Outcome observations linked to decision trace and optional fact evidence row."""

    __tablename__ = "trace_outcome"
    __table_args__ = (
        CheckConstraint("metric <> ''", name="ck_trace_outcome_metric_nonempty"),
        Index("ix_trace_outcome_trace_metric_ts", "trace_id", "metric", "observed_at"),
        Index("ix_trace_outcome_fact", "linked_fact_id"),
    )

    id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        primary_key=True,
        server_default=func.gen_random_uuid(),
    )
    trace_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("trace.id", ondelete="CASCADE", name="fk_trace_outcome_trace_id_trace"),
        nullable=False,
    )
    metric: Mapped[str] = mapped_column(TEXT, nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    linked_fact_id: Mapped[UUID | None] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey("fact.id", ondelete="SET NULL", name="fk_trace_outcome_linked_fact_id_fact"),
        nullable=True,
    )
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class WorldEvalScoreboardRecord(Base):
    """Offline evaluation aggregate for a world snapshot (hit@k + lift)."""

    __tablename__ = "world_eval_scoreboard"
    __table_args__ = (Index("ix_world_eval_scoreboard_evaluated_at", "evaluated_at"),)

    snapshot_id: Mapped[UUID] = mapped_column(
        SAUUID(as_uuid=True),
        ForeignKey(
            "world_snapshot.id",
            ondelete="CASCADE",
            name="fk_world_eval_scoreboard_snapshot_id_world_snapshot",
        ),
        primary_key=True,
        nullable=False,
    )
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    case_count: Mapped[int] = mapped_column(Integer, nullable=False)
    hit_at_10: Mapped[float] = mapped_column(Float, nullable=False)
    avg_lift: Mapped[float] = mapped_column(Float, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
