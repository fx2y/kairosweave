"""Content blob repository: idempotent persistence keyed by sha256."""

from __future__ import annotations

from kairosweave.infra.db.models import ContentRecord
from sqlalchemy.orm import Session


class ContentRepository:
    """Stub for CY1A ingest vertical."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(self, record: ContentRecord) -> ContentRecord:
        self._session.add(record)
        self._session.flush()
        return record
