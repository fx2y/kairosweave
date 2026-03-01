"""spine: add pg_trgm/vector extensions and content/entity/mention tables

Revision ID: 20260228_0002
Revises: 20260228_0001
Create Date: 2026-02-28 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260228_0002"
down_revision = "20260228_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ST06: extensions first; idempotent
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "content",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("media_type", sa.String(128), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("s3_key", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("uri", sa.Text(), nullable=True),
        sa.Column("meta", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_content"),
        sa.UniqueConstraint("sha256", name="uq_content_sha256"),
    )

    op.create_table(
        "entity",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("context", sa.Text(), nullable=False),
        sa.Column("type", sa.String(128), nullable=False),
        sa.Column("canonical_key", sa.Text(), nullable=True),
        sa.Column("props", postgresql.JSONB(), server_default=sa.text("'{}'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_entity"),
        sa.UniqueConstraint("canonical_key", name="uq_entity_canonical_key"),
    )
    op.create_index("ix_entity_type", "entity", ["type"])

    op.create_table(
        "entity_alias",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entity.id"],
            name="fk_entity_alias_entity_id_entity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_entity_alias"),
    )
    op.create_index("ix_entity_alias_entity_id", "entity_alias", ["entity_id"])
    # ST11: GIN trigram index for fuzzy alias search
    op.create_index(
        "ix_entity_alias_alias_trgm",
        "entity_alias",
        ["alias"],
        postgresql_using="gin",
        postgresql_ops={"alias": "gin_trgm_ops"},
    )

    op.create_table(
        "entity_redirect",
        sa.Column("from_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("to_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["from_id"], ["entity.id"], name="fk_entity_redirect_from_id_entity", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["to_id"], ["entity.id"], name="fk_entity_redirect_to_id_entity", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("from_id", name="pk_entity_redirect"),
    )
    op.create_index("ix_entity_redirect_to_id", "entity_redirect", ["to_id"])

    op.create_table(
        "mention",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("content_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("span_start", sa.Integer(), nullable=False),
        sa.Column("span_end", sa.Integer(), nullable=False),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("method", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(
            ["content_id"],
            ["content.id"],
            name="fk_mention_content_id_content",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["entity.id"],
            name="fk_mention_entity_id_entity",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mention"),
    )
    op.create_index("ix_mention_content_id", "mention", ["content_id"])
    op.create_index("ix_mention_entity_id", "mention", ["entity_id"])


def downgrade() -> None:
    op.drop_table("mention")
    op.drop_table("entity_redirect")
    op.drop_table("entity_alias")
    op.drop_table("entity")
    op.drop_table("content")
    op.execute("DROP EXTENSION IF EXISTS vector")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
