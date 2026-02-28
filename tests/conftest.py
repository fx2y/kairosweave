from __future__ import annotations

import os
import subprocess
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker
from testcontainers.postgres import PostgresContainer

from kairosweave.app import create_app
from kairosweave.config import Settings
from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db import EventRepository
from kairosweave.services.seeding import seed_events


@pytest.fixture(scope="session")
def database_url() -> str:
    with PostgresContainer(
        image="pgvector/pgvector:pg18-trixie",
        username="postgres",
        password="postgres",
        dbname="app_test",
    ) as container:
        raw = container.get_connection_url()
        if raw.startswith("postgresql+psycopg2://"):
            normalized = raw.replace("postgresql+psycopg2://", "postgresql+psycopg://", 1)
        elif raw.startswith("postgresql://"):
            normalized = raw.replace("postgresql://", "postgresql+psycopg://", 1)
        else:
            normalized = raw

        env = os.environ | {"DATABASE_URL": normalized}
        subprocess.run(["uv", "run", "alembic", "upgrade", "head"], check=True, env=env)
        yield normalized


@pytest.fixture(scope="session")
def db_engine(database_url: str) -> Engine:
    engine = create_engine(database_url, future=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def db_connection(db_engine: Engine) -> Connection:
    connection = db_engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


@pytest.fixture()
def db_session_factory(db_connection: Connection) -> sessionmaker[Session]:
    return sessionmaker(bind=db_connection, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(db_session_factory: sessionmaker[Session]) -> Session:
    with db_session_factory() as session:
        yield session


@pytest.fixture()
def app(database_url: str, db_session_factory: sessionmaker[Session]):
    base = Settings.from_env()
    settings = replace(base, database_url=database_url)
    return create_app(settings=settings, session_factory=db_session_factory)


@pytest.fixture()
def client(app) -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def seeded_events(db_session: Session) -> tuple[DomainEvent, ...]:
    events = (
        DomainEvent(
            stream="test-stream",
            kind="created",
            payload={"i": 1},
            recorded_at=datetime(2025, 1, 1, 12, 0, tzinfo=UTC),
        ),
        DomainEvent(
            stream="test-stream",
            kind="updated",
            payload={"i": 2},
            recorded_at=datetime(2025, 1, 1, 12, 1, tzinfo=UTC),
        ),
    )
    repository = EventRepository(db_session)
    seed_events(repository, events)
    db_session.commit()
    return events
