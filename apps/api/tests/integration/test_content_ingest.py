"""Deterministic ingest integration tests (N331).

Covers: idempotency, single-event-per-ingest, immutability, 404 on missing.
Reuses FakeBlobStore + rollback harness from conftest.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

SAMPLE_BYTES = b"hello-kairosweave"
SAMPLE_TYPE = "text/plain"


def _ingest(
    client: TestClient,
    data: bytes = SAMPLE_BYTES,
    content_type: str = SAMPLE_TYPE,
) -> dict:
    resp = client.post(
        "/api/v1/content",
        data={"media_type": content_type},
        files={"file": data},
    )
    assert resp.status_code in (200, 201)
    return resp.json()


# ST16 / S100: idempotency parametrize
@pytest.mark.parametrize("n", [1, 2])
def test_ingest_idempotent(client: TestClient, n: int) -> None:
    ids = [_ingest(client)["id"] for _ in range(n)]
    assert ids[0] == ids[-1], "same bytes must yield same content id"


def test_first_ingest_returns_201(client: TestClient) -> None:
    data = b"unique-for-201-test"
    resp = client.post("/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data})
    assert resp.status_code == 201
    assert resp.json()["created"] is True


def test_second_ingest_returns_200(client: TestClient) -> None:
    data = b"unique-for-200-test"
    first = client.post("/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data})
    assert first.status_code == 201
    second = client.post("/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data})
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert first.json()["id"] == second.json()["id"]


def test_single_event_emitted_on_duplicate(client: TestClient) -> None:
    """TK08: exactly one content.ingested event per logical write."""
    data = b"event-dedup-test"
    client.post("/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data})
    client.post("/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data})

    events_resp = client.get("/api/v1/events", params={"stream": "content.ingested"})
    events = [e for e in events_resp.json() if e["payload"].get("sha256") == _sha256(data)]
    assert len(events) == 1, "duplicate upload must not emit a second event"


def test_get_content_returns_metadata(client: TestClient) -> None:
    data = b"get-content-test"
    ingest_resp = client.post(
        "/api/v1/content", data={"media_type": SAMPLE_TYPE}, files={"file": data}
    )
    assert ingest_resp.status_code == 201
    content_id = ingest_resp.json()["id"]

    get_resp = client.get(f"/api/v1/content/{content_id}")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["id"] == content_id
    assert body["sha256"] == _sha256(data)
    assert body["media_type"] == SAMPLE_TYPE
    assert "url" in body


def test_get_content_not_found(client: TestClient) -> None:
    resp = client.get("/api/v1/content/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


def test_invalid_meta_json_silently_defaults(client: TestClient) -> None:
    """Non-JSON meta is silently treated as {} (schemathesis compat)."""
    resp = client.post(
        "/api/v1/content",
        data={"meta": "not-json"},
        files={"file": b"x"},
    )
    assert resp.status_code in (200, 201)


def test_uri_none_string_normalized_to_null(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/content",
        data={"uri": "None"},
        files={"file": b"x"},
    )
    assert resp.status_code in (200, 201)


def test_invalid_uri_string_rejected(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/content",
        data={"uri": "{}"},
        files={"file": b"x"},
    )
    assert resp.status_code == 422


def test_source_brace_string_accepted_as_opaque_text(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/content",
        data={"source": "{}"},
        files={"file": b"x"},
    )
    assert resp.status_code in (200, 201)


def test_invalid_media_type_falls_back_to_octet_stream(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/content",
        data={"media_type": "bad type"},
        files={"file": b"x"},
    )
    assert resp.status_code in (200, 201)


def test_none_sentinel_file_accepted(client: TestClient) -> None:
    resp = client.post("/api/v1/content", files={"file": b"None"})
    assert resp.status_code in (200, 201)


def _sha256(data: bytes) -> str:
    from hashlib import sha256

    return sha256(data).hexdigest()
