from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import BIGINT, JSON, DateTime, String, create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from kairosweave.domain.events import DomainEvent


class Base(DeclarativeBase):
    pass


class EventRecord(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    stream: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


SessionFactory = sessionmaker[Session]


def build_engine(database_url: str) -> Engine:
    return create_engine(database_url, pool_pre_ping=True, future=True)


def build_session_factory(engine: Engine) -> SessionFactory:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def ping_database(session: Session) -> bool:
    return session.execute(select(1)).scalar_one() == 1


@dataclass(slots=True)
class PersistedEvent:
    id: int
    stream: str
    kind: str
    payload: dict[str, Any]
    recorded_at: datetime


class EventRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def append(self, event: DomainEvent) -> PersistedEvent:
        record = EventRecord(
            stream=event.stream,
            kind=event.kind,
            payload=event.payload,
            recorded_at=event.recorded_at,
        )
        self._session.add(record)
        self._session.flush()
        return self._to_persisted(record)

    def list(self, *, stream: str | None = None) -> Sequence[PersistedEvent]:
        query = select(EventRecord).order_by(EventRecord.id.asc())
        if stream is not None:
            query = query.where(EventRecord.stream == stream)
        rows = self._session.scalars(query).all()
        return tuple(self._to_persisted(row) for row in rows)

    @staticmethod
    def _to_persisted(row: EventRecord) -> PersistedEvent:
        return PersistedEvent(
            id=row.id,
            stream=row.stream,
            kind=row.kind,
            payload=row.payload,
            recorded_at=row.recorded_at,
        )
