"""Entity + alias + redirect repositories."""

from __future__ import annotations

from kairosweave.infra.db.models import EntityAliasRecord, EntityRecord
from sqlalchemy.orm import Session


class EntityRepository:
    """Stub for CY1B resolution vertical."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create(self, record: EntityRecord) -> EntityRecord:
        self._session.add(record)
        self._session.flush()
        return record

    def add_alias(self, record: EntityAliasRecord) -> EntityAliasRecord:
        self._session.add(record)
        self._session.flush()
        return record
