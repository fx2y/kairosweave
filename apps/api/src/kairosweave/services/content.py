"""Content ingest service: sha256 identity, blob+row+event triad."""

from __future__ import annotations

from hashlib import sha256
from uuid import UUID

from kairosweave.infra.blob import BlobStore
from kairosweave.infra.db.models import ContentRecord
from kairosweave.infra.db.repositories.content import ContentRepository
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.services.emit import emit


class ContentIngestService:
    """Orchestrates BlobStore + ContentRepository + emit in one transaction."""

    def __init__(
        self,
        content_repo: ContentRepository,
        event_repo: EventRepository,
        blob_store: BlobStore,
    ) -> None:
        self._content = content_repo
        self._events = event_repo
        self._blobs = blob_store

    def ingest(
        self,
        data: bytes,
        media_type: str,
        meta: dict,  # type: ignore[type-arg]
        source: str | None = None,
        uri: str | None = None,
    ) -> tuple[ContentRecord, bool]:
        """Idempotent: same bytes → same row/object. Returns (record, created).

        TK07: sha256 is the identity – never filename/time.
        TK09: no mutation path – meta merges; blobs are immutable.
        """
        sha = sha256(data).hexdigest()
        key = f"{sha[:2]}/{sha}"
        if not self._blobs.exists(key):
            self._blobs.put(key, data, media_type)
        record, created = self._content.upsert_by_sha256(
            sha256=sha,
            media_type=media_type,
            size=len(data),
            s3_key=key,
            source=source,
            uri=uri,
            meta=meta,
        )
        if created:
            # TK08: every mutation leaves exactly one receipt event in same tx boundary
            emit(
                "content.ingested",
                {"content_id": str(record.id), "sha256": sha},
                [],
                self._events,
            )
        return record, created

    def get_url(self, s3_key: str) -> str:
        return self._blobs.get_url(s3_key)

    def get_by_id(self, content_id: UUID) -> ContentRecord | None:
        return self._content.get_by_id(content_id)
