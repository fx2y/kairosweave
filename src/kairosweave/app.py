from __future__ import annotations

from fastapi import FastAPI

from kairosweave.api.routes import events, health
from kairosweave.config import Settings
from kairosweave.infra.db import SessionFactory, build_engine, build_session_factory


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: SessionFactory | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    resolved_session_factory = session_factory
    if resolved_session_factory is None:
        engine = build_engine(resolved_settings.database_url)
        resolved_session_factory = build_session_factory(engine)

    app = FastAPI(title="Kairosweave API", version="0.1.0")
    app.state.settings = resolved_settings
    app.state.session_factory = resolved_session_factory

    app.include_router(health.router)
    app.include_router(events.router)

    return app
