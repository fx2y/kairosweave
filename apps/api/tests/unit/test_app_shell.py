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
        temporal_address="127.0.0.1:7233",
        temporal_namespace="default",
        temporal_task_queue="test-trace",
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


def test_openapi_error_responses_use_problem_schema(shell_app) -> None:
    spec = shell_app.openapi()
    content_get = spec["paths"]["/api/v1/content/{content_id}"]["get"]["responses"]
    entity_get = spec["paths"]["/api/v1/entity/{entity_id}"]["get"]["responses"]

    assert content_get["404"]["content"]["application/json"]["schema"]["$ref"].endswith("/Problem")
    assert entity_get["404"]["content"]["application/json"]["schema"]["$ref"].endswith("/Problem")


def test_openapi_400_allows_parser_plain_text(shell_app) -> None:
    spec = shell_app.openapi()
    trace_post = spec["paths"]["/api/v1/traces"]["post"]["responses"]["400"]["content"]

    assert trace_post["application/json"]["schema"]["$ref"].endswith("/Problem")
    assert trace_post["text/plain"]["schema"]["type"] == "string"


def test_openapi_post_routes_link_to_follow_up_gets(shell_app) -> None:
    spec = shell_app.openapi()
    content_post = spec["paths"]["/api/v1/content"]["post"]["responses"]
    entity_post = spec["paths"]["/api/v1/entity"]["post"]["responses"]

    for status in ("200", "201"):
        assert (
            content_post[status]["links"]["fetchContentById"]["parameters"]["content_id"]
            == "$response.body#/id"
        )
        assert (
            entity_post[status]["links"]["fetchEntityById"]["parameters"]["entity_id"]
            == "$response.body#/id"
        )


def test_openapi_by_id_params_are_tight_uuid_patterns(shell_app) -> None:
    spec = shell_app.openapi()
    content_param = spec["paths"]["/api/v1/content/{content_id}"]["get"]["parameters"][0]["schema"]
    entity_param = spec["paths"]["/api/v1/entity/{entity_id}"]["get"]["parameters"][0]["schema"]

    assert content_param["pattern"].startswith("^[0-9a-fA-F]")
    assert entity_param["pattern"] == content_param["pattern"]
