from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from kairosweave.app import create_app
from kairosweave.config import Settings


@pytest.fixture()
def minimal_settings() -> Settings:
    return Settings(
        app_name="test",
        app_env="test",
        database_url="postgresql+psycopg://x:x@localhost/x",
        minio_endpoint="http://localhost:9000",
        minio_region="us-east-1",
        minio_root_user="x",
        minio_root_password="x",
        minio_bucket="test",
    )


@pytest.fixture()
def shell_app(minimal_settings: Settings):
    return create_app(settings=minimal_settings, session_factory=MagicMock())


def test_custom_openapi_memoized(shell_app) -> None:
    """Second openapi() call returns the same cached dict object (no regen)."""
    first = shell_app.openapi()
    second = shell_app.openapi()
    assert first is second, "openapi_schema not memoized – regen on every call"


def test_openapi_url_is_versioned(shell_app) -> None:
    """OpenAPI spec served at /api/v1/openapi.json – ABI locked (TK01)."""
    assert shell_app.openapi_url == "/api/v1/openapi.json"


def test_data_routes_prefixed_v1(shell_app) -> None:
    """All data endpoints must live under /api/v1 – ABI mandate (TK01)."""
    probe_paths = {"/healthz", "/readyz"}
    doc_paths = {
        "/docs",
        "/redoc",
        "/api/v1/openapi.json",
        "/openapi.json",
        "/docs/oauth2-redirect",
    }
    allowed_roots = probe_paths | doc_paths
    paths = {r.path for r in shell_app.routes if hasattr(r, "path")}  # type: ignore[union-attr]
    data_paths = {p for p in paths if p not in allowed_roots and p}
    non_v1 = {p for p in data_paths if not p.startswith("/api/v1")}
    assert not non_v1, f"Non-versioned data paths: {non_v1}"
