from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from kairosweave.api.deps import get_event_service, get_session
from kairosweave.api.schemas import STREAM_TOKEN_PATTERN, ClockResponse, EventCreate, EventView
from kairosweave.services.events import EventService
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

router = APIRouter(prefix="/events", tags=["events"])


@router.post(
    "",
    response_model=EventView,
    status_code=201,
    responses={
        400: {"description": "Malformed JSON body"},
        422: {"description": "Invalid event payload"},
    },
)
def append_event(
    payload: EventCreate,
    service: EventService = Depends(get_event_service),
    session: Session = Depends(get_session),
) -> EventView:
    try:
        persisted = service.append(payload.stream, payload.kind, payload.payload)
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
    service: EventService = Depends(get_event_service),
) -> list[EventView]:
    return [EventView.model_validate(e) for e in service.list(stream=stream)]


@router.get("/clock", response_model=ClockResponse)
def event_clock(
    stream: str | None = Query(
        default=None, min_length=1, max_length=128, pattern=STREAM_TOKEN_PATTERN
    ),
    service: EventService = Depends(get_event_service),
) -> ClockResponse:
    now, source = service.clock(stream=stream)
    return ClockResponse(now=now, source=source)
