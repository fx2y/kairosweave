"""Infra DB package: backward-compat re-exports + public API surface."""

from kairosweave.infra.db.base import (
    Base,
    SessionFactory,
    build_engine,
    build_session_factory,
    get_session,
    ping_database,
)
from kairosweave.infra.db.models import (
    ContentRecord,
    EntityAliasRecord,
    EntityRecord,
    EntityRedirectRecord,
    EventRecord,
    MentionRecord,
)
from kairosweave.infra.db.repositories import (
    ContentRepository,
    EntityRepository,
    EventRepository,
    MentionRepository,
    PersistedEvent,
)

__all__ = [
    "Base",
    "ContentRecord",
    "ContentRepository",
    "EntityAliasRecord",
    "EntityRecord",
    "EntityRedirectRecord",
    "EntityRepository",
    "EventRecord",
    "EventRepository",
    "MentionRecord",
    "MentionRepository",
    "PersistedEvent",
    "SessionFactory",
    "build_engine",
    "build_session_factory",
    "get_session",
    "ping_database",
]
