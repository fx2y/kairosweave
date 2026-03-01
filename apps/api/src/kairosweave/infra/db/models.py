"""All SQLAlchemy ORM models for the spine schema."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from kairosweave.infra.db.base import Base
from sqlalchemy import (
    BIGINT,
    JSON,
    TEXT,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy import (
    UUID as SAUUID,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class EventRecord(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    stream: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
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
