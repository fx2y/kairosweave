from __future__ import annotations

from collections.abc import Iterator
from typing import cast

from fastapi import Depends, Request
from kairosweave.config import Settings
from kairosweave.infra.blob import BlobStore
from kairosweave.infra.db import ContentRepository, EventRepository, SessionFactory
from kairosweave.services.content import ContentIngestService
from kairosweave.services.events import EventService
from sqlalchemy.orm import Session


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_session(request: Request) -> Iterator[Session]:
    session_factory = cast(SessionFactory, request.app.state.session_factory)
    with session_factory() as session:
        yield session


def get_blob_store(request: Request) -> BlobStore:
    return cast(BlobStore, request.app.state.blob_store)


def get_event_service(session: Session = Depends(get_session)) -> EventService:
    return EventService(EventRepository(session))


def get_content_service(
    session: Session = Depends(get_session),
    blob_store: BlobStore = Depends(get_blob_store),
) -> ContentIngestService:
    return ContentIngestService(
        content_repo=ContentRepository(session),
        event_repo=EventRepository(session),
        blob_store=blob_store,
    )
