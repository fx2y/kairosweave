"""Mention repository: idempotent mention persistence."""

from __future__ import annotations

from uuid import UUID

from kairosweave.infra.db.models import MentionRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session


class MentionRepository:
    """Idempotent mention storage (N513 / ST14 / C17).

    Upsert on composite unique key (content_id, entity_id, span_start, span_end).
    Re-processing same content yields zero duplicate rows.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(self, record: MentionRecord) -> MentionRecord:
        """Insert or skip on conflict; returns existing row if already present.

        ST14: ON CONFLICT (content_id, entity_id, span_start, span_end) DO NOTHING.
        """
        self._session.execute(
            text(
                "INSERT INTO mention"
                " (content_id, entity_id, span_start, span_end, surface, confidence, method)"
                " VALUES (:cid, :eid, :s, :e, :surf, :conf, :meth)"
                " ON CONFLICT (content_id, entity_id, span_start, span_end) DO NOTHING"
            ),
            {
                "cid": str(record.content_id),
                "eid": str(record.entity_id),
                "s": record.span_start,
                "e": record.span_end,
                "surf": record.surface,
                "conf": record.confidence,
                "meth": record.method,
            },
        )
        # Return the persisted row (existing or new)
        return self._session.scalars(
            select(MentionRecord).where(
                MentionRecord.content_id == record.content_id,
                MentionRecord.entity_id == record.entity_id,
                MentionRecord.span_start == record.span_start,
                MentionRecord.span_end == record.span_end,
            )
        ).one()

    def get_by_content(self, content_id: UUID) -> list[MentionRecord]:
        """Return all mentions for a content record, ordered by span_start."""
        return list(
            self._session.scalars(
                select(MentionRecord)
                .where(MentionRecord.content_id == content_id)
                .order_by(MentionRecord.span_start)
            ).all()
        )
