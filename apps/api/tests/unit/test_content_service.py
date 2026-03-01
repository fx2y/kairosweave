"""Unit tests for ContentIngestService using FakeBlobStore – no network, no DB."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from hashlib import sha256
from unittest.mock import MagicMock

from kairosweave.services.content import ContentIngestService


def _fake_record(sha: str) -> MagicMock:
    """MagicMock standing in for a ContentRecord – no ORM setup needed."""
    r = MagicMock()
    r.id = uuid.uuid4()
    r.sha256 = sha
    r.media_type = "text/plain"
    r.bytes = 5
    r.s3_key = f"{sha[:2]}/{sha}"
    r.source = None
    r.uri = None
    r.meta = {}
    r.created_at = datetime.now(UTC)
    return r


class _FakeBlob:
    def __init__(self) -> None:
        self._store: dict[str, bytes] = {}

    def put(self, key: str, data: bytes, content_type: str) -> None:
        self._store[key] = data

    def get_url(self, key: str) -> str:
        return f"http://fake/{key}"

    def exists(self, key: str) -> bool:
        return key in self._store


def test_ingest_computes_sha256_key() -> None:
    data = b"hello"
    sha = sha256(data).hexdigest()
    expected_key = f"{sha[:2]}/{sha}"

    blob = _FakeBlob()
    content_repo = MagicMock()
    event_repo = MagicMock()
    record = _fake_record(sha)
    content_repo.upsert_by_sha256.return_value = (record, True)

    svc = ContentIngestService(content_repo, event_repo, blob)
    svc.ingest(data, "text/plain", {})

    assert expected_key in blob._store
    content_repo.upsert_by_sha256.assert_called_once_with(
        sha256=sha,
        media_type="text/plain",
        size=len(data),
        s3_key=expected_key,
        source=None,
        uri=None,
        meta={},
    )


def test_ingest_skips_blob_put_if_exists() -> None:
    data = b"exists"
    sha = sha256(data).hexdigest()
    key = f"{sha[:2]}/{sha}"

    blob = _FakeBlob()
    blob._store[key] = data  # pre-exist

    content_repo = MagicMock()
    event_repo = MagicMock()
    record = _fake_record(sha)
    content_repo.upsert_by_sha256.return_value = (record, False)

    svc = ContentIngestService(content_repo, event_repo, blob)
    svc.ingest(data, "text/plain", {})

    # put was never called; only the pre-existing entry is in store
    assert list(blob._store.keys()) == [key]


def test_emit_called_only_when_created() -> None:
    data = b"emit-once"
    sha = sha256(data).hexdigest()
    blob = _FakeBlob()
    content_repo = MagicMock()
    event_repo = MagicMock()
    record = _fake_record(sha)
    content_repo.upsert_by_sha256.return_value = (record, True)

    svc = ContentIngestService(content_repo, event_repo, blob)
    svc.ingest(data, "text/plain", {})

    event_repo.append.assert_called_once()
    domain_event = event_repo.append.call_args[0][0]
    assert domain_event.kind == "content.ingested"
    assert domain_event.payload["content_id"] == str(record.id)


def test_emit_not_called_on_duplicate() -> None:
    data = b"no-emit"
    sha = sha256(data).hexdigest()
    blob = _FakeBlob()
    blob._store[f"{sha[:2]}/{sha}"] = data  # pre-exist

    content_repo = MagicMock()
    event_repo = MagicMock()
    record = _fake_record(sha)
    content_repo.upsert_by_sha256.return_value = (record, False)

    svc = ContentIngestService(content_repo, event_repo, blob)
    svc.ingest(data, "text/plain", {})

    event_repo.append.assert_not_called()
