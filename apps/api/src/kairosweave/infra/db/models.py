"""All SQLAlchemy ORM models for the spine schema."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from kairosweave.infra.db.base import Base
from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BIGINT,
    TEXT,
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
