"""Event ledger repository: append-only event persistence."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db.models import EventRecord
from sqlalchemy import select
from sqlalchemy.orm import Session


@dataclass(slots=True)
class PersistedEvent:
    id: int
    stream: str
    kind: str
    payload: dict[str, Any]
    recorded_at: datetime


class EventRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def append(self, event: DomainEvent) -> PersistedEvent:
        record = EventRecord(
            stream=event.stream,
            kind=event.kind,
            payload=event.payload,
            recorded_at=event.recorded_at,
        )
        self._session.add(record)
        self._session.flush()
        return self._to_persisted(record)

    def list(self, *, stream: str | None = None) -> Sequence[PersistedEvent]:
        query = select(EventRecord).order_by(EventRecord.id.asc())
        if stream is not None:
            query = query.where(EventRecord.stream == stream)
        rows = self._session.scalars(query).all()
        return tuple(self._to_persisted(row) for row in rows)

    @staticmethod
    def _to_persisted(row: EventRecord) -> PersistedEvent:
        return PersistedEvent(
            id=row.id,
            stream=row.stream,
            kind=row.kind,
            payload=row.payload,
            recorded_at=row.recorded_at,
        )
