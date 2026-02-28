from __future__ import annotations

from collections.abc import Iterable

from kairosweave.domain.events import DomainEvent, default_seed_events
from kairosweave.infra.db import EventRepository


def seed_events(repository: EventRepository, events: Iterable[DomainEvent] | None = None) -> int:
    materialized = tuple(events) if events is not None else default_seed_events()
    for event in materialized:
        repository.append(event)
    return len(materialized)
