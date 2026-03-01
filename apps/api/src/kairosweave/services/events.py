from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from kairosweave.domain.clock import EventClock
from kairosweave.domain.events import DomainEvent
from kairosweave.domain.sanitize import sanitize_json
from kairosweave.infra.db import EventRepository, PersistedEvent


class EventService:
    """Thin domain service: orchestrates repo + clock; route-agnostic."""

    def __init__(self, repo: EventRepository) -> None:
        self._repo = repo

    def append(self, stream: str, kind: str, payload: dict) -> PersistedEvent:  # type: ignore[type-arg]
        safe_payload: dict = sanitize_json(payload)  # type: ignore[assignment]
        event = DomainEvent(
            stream=stream,
            kind=kind,
            payload=safe_payload,
            recorded_at=datetime.now(UTC),
        )
        return self._repo.append(event)

    def list(self, stream: str | None = None) -> Sequence[PersistedEvent]:
        return self._repo.list(stream=stream)

    def clock(self, stream: str | None = None) -> tuple[datetime, str]:
        records = self._repo.list(stream=stream)
        events = [
            DomainEvent(
                stream=r.stream,
                kind=r.kind,
                payload=r.payload,
                recorded_at=r.recorded_at,
            )
            for r in records
        ]
        source = "event-stream" if events else "system-clock"
        return EventClock.now(events), source
