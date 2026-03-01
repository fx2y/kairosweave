"""Content ingest service: sha256 identity, blob+row+event triad."""

from __future__ import annotations

from hashlib import sha256
from uuid import UUID

from kairosweave.domain.fact import FactExtractionProtocol
from kairosweave.infra.blob import BlobStore
from kairosweave.infra.db.models import ContentRecord
from kairosweave.infra.db.repositories.content import ContentRepository
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.services.emit import emit
from kairosweave.services.mention import MentionService


class ContentIngestService:
    """Orchestrates BlobStore + ContentRepository + emit in one transaction."""

    def __init__(
        self,
        content_repo: ContentRepository,
        event_repo: EventRepository,
        blob_store: BlobStore,
        mention_service: MentionService | None = None,
        fact_extractor: FactExtractionProtocol | None = None,
        fact_service: object | None = None,  # FactIngestService; avoid circular import
    ) -> None:
        self._content = content_repo
        self._events = event_repo
        self._blobs = blob_store
        self._mentions = mention_service
        self._fact_extractor = fact_extractor
        self._fact_service = fact_service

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
        TK09: no mutation path – duplicate ingest is a no-op; blobs are immutable.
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
            self._extract_mentions(record.id, data, media_type)
            self._extract_facts(record.id, data, media_type)
        return record, created

    def get_url(self, s3_key: str) -> str:
        return self._blobs.get_url(s3_key)

    def get_by_id(self, content_id: UUID) -> ContentRecord | None:
        return self._content.get_by_id(content_id)

    def _extract_mentions(self, content_id: UUID, data: bytes, media_type: str) -> None:
        """Run mention extraction for UTF-8 text payloads when mention service is configured."""
        if self._mentions is None or not media_type.startswith("text/"):
            return
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return
        if not text.strip():
            return
        self._mentions.extract_and_persist(content_id, text)

    def _extract_facts(self, content_id: UUID, data: bytes, media_type: str) -> None:
        """Run fact extraction for UTF-8 text payloads (N321).

        Uses content_id as source_run_id → idempotent: same content never re-extracts.
        Catches extractor errors and emits fact.extraction_failed receipt (N314).
        """
        if self._fact_extractor is None or self._fact_service is None:
            return
        if not media_type.startswith("text/"):
            return
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return
        if not text.strip():
            return
        try:
            payloads = self._fact_extractor.extract(text)
        except Exception as exc:
            self._fact_service.emit_failure(  # type: ignore[union-attr]
                source_run_id=content_id,
                error=exc,
                raw=text,
                attempt=1,
            )
            return
        for payload in payloads:
            self._fact_service.ingest(  # type: ignore[union-attr]
                payload, source_run_id=content_id, content_id=content_id
            )
