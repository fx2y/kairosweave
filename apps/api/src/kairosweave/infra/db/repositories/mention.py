"""Mention repository: idempotent mention persistence."""

from __future__ import annotations

from kairosweave.infra.db.models import MentionRecord
from sqlalchemy.orm import Session


class MentionRepository:
    """Stub for CY1C mention pipeline."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(self, record: MentionRecord) -> MentionRecord:
        self._session.add(record)
        self._session.flush()
        return record
