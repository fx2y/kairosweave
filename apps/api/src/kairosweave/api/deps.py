from __future__ import annotations

from collections.abc import Iterator
from typing import cast

from fastapi import Depends, Request
from kairosweave.config import Settings
from kairosweave.domain.fact import NoopFactExtractor
from kairosweave.infra.blob import BlobStore
from kairosweave.infra.db import (
    ContentRepository,
    EntityRepository,
    EventRepository,
    FactRepository,
    MentionRepository,
    SessionFactory,
)
from kairosweave.services.content import ContentIngestService
from kairosweave.services.context import ContextService
from kairosweave.services.entity import EntityCommandService
from kairosweave.services.events import EventService
from kairosweave.services.fact import FactIngestService
from kairosweave.services.mention import MentionService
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
    request: Request,
    session: Session = Depends(get_session),
    blob_store: BlobStore = Depends(get_blob_store),
) -> ContentIngestService:
    settings = cast(Settings, request.app.state.settings)
    return ContentIngestService(
        content_repo=ContentRepository(session),
        event_repo=EventRepository(session),
        blob_store=blob_store,
        mention_service=MentionService(
            mention_repo=MentionRepository(session),
            entity_repo=EntityRepository(session),
            event_repo=EventRepository(session),
            fuzzy_threshold=settings.entity_fuzzy_threshold,
        ),
        fact_extractor=NoopFactExtractor(),
        fact_service=FactIngestService(
            fact_repo=FactRepository(session),
            event_repo=EventRepository(session),
        ),
    )


def get_entity_service(
    request: Request,
    session: Session = Depends(get_session),
) -> EntityCommandService:
    settings = cast(Settings, request.app.state.settings)
    return EntityCommandService(
        entity_repo=EntityRepository(session),
        event_repo=EventRepository(session),
        fuzzy_threshold=settings.entity_fuzzy_threshold,
    )


def get_context_service(session: Session = Depends(get_session)) -> ContextService:
    return ContextService(fact_repo=FactRepository(session))
