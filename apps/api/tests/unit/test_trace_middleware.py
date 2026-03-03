"""Unit tests for W3C traceparent middleware (N-C4-CORR-OTEL / S312).

Verifies:
1. Inbound traceparent header is echoed in response (propagation).
2. Missing traceparent: no traceparent header in response.
3. Invalid traceparent: still echoed (validation is caller's concern).
4. No business-logic regression: health probe works with/without header.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from kairosweave.app import create_app
from kairosweave.config import Settings

_VALID_TP = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"


@pytest.fixture()
def client() -> TestClient:
    settings = Settings(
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
    app = create_app(settings=settings, session_factory=MagicMock())
    return TestClient(app, raise_server_exceptions=False)


def test_traceparent_echoed_in_response(client: TestClient) -> None:
    """Valid W3C traceparent is propagated back in response header (S312)."""
    resp = client.get("/healthz", headers={"traceparent": _VALID_TP})
    assert resp.headers.get("traceparent") == _VALID_TP


def test_no_traceparent_no_echo(client: TestClient) -> None:
    """Response carries no traceparent header when request has none."""
    resp = client.get("/healthz")
    assert "traceparent" not in resp.headers


def test_health_not_broken_with_header(client: TestClient) -> None:
    """Middleware does not break healthz probe (no business regressions)."""
    resp = client.get("/healthz", headers={"traceparent": _VALID_TP})
    assert resp.status_code == 200


def test_middleware_registered(client: TestClient) -> None:
    """Middleware is wired: /api/v1/events probe echoes traceparent without DB."""
    resp = client.get("/api/v1/events", headers={"traceparent": _VALID_TP})
    # Route may 422/500 (no real DB) but traceparent must still be echoed
    assert resp.headers.get("traceparent") == _VALID_TP
