from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from kairosweave.api.deps import get_session
from kairosweave.api.schemas import STREAM_TOKEN_PATTERN, ClockResponse, EventCreate, EventView
from kairosweave.domain.clock import EventClock
from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db import EventRepository

router = APIRouter(prefix="/events", tags=["events"])


@router.post(
    "",
    response_model=EventView,
    status_code=201,
    responses={400: {"description": "Malformed JSON body"}},
)
def append_event(payload: EventCreate, session: Session = Depends(get_session)) -> EventView:
    repository = EventRepository(session)
    event = DomainEvent(
        stream=payload.stream,
        kind=payload.kind,
        payload=payload.payload,
        recorded_at=datetime.now(UTC),
    )
    try:
        persisted = repository.append(event)
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail="invalid event payload") from exc

    return EventView.model_validate(persisted)


@router.get("", response_model=list[EventView])
def list_events(
    stream: str | None = Query(
        default=None, min_length=1, max_length=128, pattern=STREAM_TOKEN_PATTERN
    ),
    session: Session = Depends(get_session),
) -> list[EventView]:
    repository = EventRepository(session)
    return [EventView.model_validate(event) for event in repository.list(stream=stream)]


@router.get("/clock", response_model=ClockResponse)
def event_clock(
    stream: str | None = Query(
        default=None, min_length=1, max_length=128, pattern=STREAM_TOKEN_PATTERN
    ),
    session: Session = Depends(get_session),
) -> ClockResponse:
    repository = EventRepository(session)
    events = [
        DomainEvent(
            stream=item.stream,
            kind=item.kind,
            payload=item.payload,
            recorded_at=item.recorded_at,
        )
        for item in repository.list(stream=stream)
    ]
    source = "event-stream" if events else "system-clock"
    return ClockResponse(now=EventClock.now(events), source=source)
