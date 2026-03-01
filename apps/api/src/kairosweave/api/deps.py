from __future__ import annotations

from collections.abc import Iterator
from typing import cast

from fastapi import Depends, Request
from kairosweave.config import Settings
from kairosweave.infra.db import EventRepository, SessionFactory
from kairosweave.services.events import EventService
from sqlalchemy.orm import Session


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_session(request: Request) -> Iterator[Session]:
    session_factory = cast(SessionFactory, request.app.state.session_factory)
    with session_factory() as session:
        yield session


def get_event_service(session: Session = Depends(get_session)) -> EventService:
    return EventService(EventRepository(session))
