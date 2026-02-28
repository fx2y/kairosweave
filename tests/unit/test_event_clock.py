from __future__ import annotations

from datetime import UTC, datetime

from kairosweave.domain.clock import EventClock
from kairosweave.domain.events import DomainEvent


def test_event_clock_prefers_latest_event() -> None:
    events = (
        DomainEvent("s", "a", {}, datetime(2025, 1, 1, 0, 0, tzinfo=UTC)),
        DomainEvent("s", "b", {}, datetime(2025, 1, 1, 0, 1, tzinfo=UTC)),
    )

    assert EventClock.now(events) == datetime(2025, 1, 1, 0, 1, tzinfo=UTC)


def test_event_clock_uses_fallback_on_empty_stream() -> None:
    fallback = datetime(2025, 2, 1, 0, 0, tzinfo=UTC)

    assert EventClock.now((), fallback=fallback) == fallback
