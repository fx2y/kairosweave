from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from kairosweave.api.deps import get_workflow_adapter
from kairosweave.app import create_app
from kairosweave.config import Settings
from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db import EventRepository
from kairosweave.services.seeding import seed_events
from kairosweave.temporal.ports import FakeWorkflowAdapter
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker
from testcontainers.postgres import PostgresContainer


class FakeBlobStore:
    """In-memory BlobStore for tests – no network required."""

    def __init__(self) -> None:
        self._store: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._store[key] = data

    def get_url(self, key: str) -> str:
        return f"http://fake-blob/{key}"

    def exists(self, key: str) -> bool:
        return key in self._store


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

        alembic_cfg = AlembicConfig("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", normalized)
        alembic_command.upgrade(alembic_cfg, "head")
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
        if transaction.is_active:
            transaction.rollback()
        connection.close()


@pytest.fixture()
def db_session_factory(db_connection: Connection) -> sessionmaker[Session]:
    return sessionmaker(bind=db_connection, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(db_session_factory: sessionmaker[Session]) -> Session:
    with db_session_factory() as session:
        # Keep test-level outer transaction intact even when tests call session.commit().
        session.begin_nested()

        @event.listens_for(session, "after_transaction_end")
        def _restart_savepoint(sess: Session, trans: object) -> None:
            parent = getattr(trans, "parent", None)
            is_nested = bool(getattr(trans, "nested", False))
            parent_is_nested = bool(getattr(parent, "nested", False)) if parent else False
            if is_nested and not parent_is_nested:
                sess.begin_nested()

        yield session


@pytest.fixture()
def fake_blob_store() -> FakeBlobStore:
    return FakeBlobStore()


@pytest.fixture()
def app(
    database_url: str,
    db_session_factory: sessionmaker[Session],
    fake_blob_store: FakeBlobStore,
):
    base = Settings.from_env()
    settings = replace(base, database_url=database_url)
    app = create_app(
        settings=settings, session_factory=db_session_factory, blob_store=fake_blob_store
    )
    workflow = FakeWorkflowAdapter()
    app.dependency_overrides[get_workflow_adapter] = lambda: workflow
    app.state.test_workflow_adapter = workflow
    return app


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
