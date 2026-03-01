from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True, slots=True)
class DomainEvent:
    stream: str
    kind: str
    payload: dict[str, Any]
    recorded_at: datetime


def default_seed_events() -> tuple[DomainEvent, ...]:
    return (
        DomainEvent(
            stream="system",
            kind="seeded",
            payload={"source": "bootstrap", "index": 1},
            recorded_at=datetime(2025, 1, 1, 0, 0, tzinfo=UTC),
        ),
        DomainEvent(
            stream="system",
            kind="seeded",
            payload={"source": "bootstrap", "index": 2},
            recorded_at=datetime(2025, 1, 1, 0, 1, tzinfo=UTC),
        ),
    )
