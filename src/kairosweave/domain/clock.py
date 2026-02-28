from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from kairosweave.domain.events import DomainEvent


class EventClock:
    @staticmethod
    def now(events: Iterable[DomainEvent], *, fallback: datetime | None = None) -> datetime:
        newest = max((event.recorded_at for event in events), default=None)
        if newest is not None:
            return newest

        return fallback if fallback is not None else datetime.now(UTC)
