"""Content blob repository: idempotent persistence keyed by sha256."""

from __future__ import annotations

import json
from uuid import UUID

from kairosweave.infra.db.models import ContentRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session


class ContentRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert_by_sha256(
        self,
        sha256: str,
        media_type: str,
        size: int,
        s3_key: str,
        source: str | None,
        uri: str | None,
        meta: dict,  # type: ignore[type-arg]
    ) -> tuple[ContentRecord, bool]:
        """Insert or merge meta on conflict; returns (record, created)."""
        result = self._session.execute(
            text(
                """
                INSERT INTO content(sha256, media_type, bytes, s3_key, source, uri, meta)
                VALUES (:sha256, :media_type, :bytes, :s3_key, :source, :uri,
                        CAST(:meta AS jsonb))
                ON CONFLICT (sha256) DO UPDATE
                  SET meta = content.meta || EXCLUDED.meta
                RETURNING id, (xmax = 0) AS created
                """
            ),
            {
                "sha256": sha256,
                "media_type": media_type,
                "bytes": size,
                "s3_key": s3_key,
                "source": source,
                "uri": uri,
                "meta": json.dumps(meta),
            },
        )
        row = result.one()
        content_id: UUID = row[0]
        created: bool = bool(row[1])
        record = self._session.get(ContentRecord, content_id)
        assert record is not None  # row just inserted/updated
        return record, created

    def get_by_id(self, content_id: UUID) -> ContentRecord | None:
        return self._session.scalars(
            select(ContentRecord).where(ContentRecord.id == content_id)
        ).first()
