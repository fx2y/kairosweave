from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db import EventRepository


def test_repository_is_append_only(db_session: Session) -> None:
    repository = EventRepository(db_session)
    first = repository.append(
        DomainEvent(
            stream="append-only",
            kind="created",
            payload={"v": 1},
            recorded_at=datetime(2025, 1, 1, tzinfo=UTC),
        )
    )
    second = repository.append(
        DomainEvent(
            stream="append-only",
            kind="updated",
            payload={"v": 2},
            recorded_at=datetime(2025, 1, 2, tzinfo=UTC),
        )
    )
    db_session.commit()

    events = repository.list(stream="append-only")
    assert [event.id for event in events] == [first.id, second.id]
    assert [event.kind for event in events] == ["created", "updated"]
