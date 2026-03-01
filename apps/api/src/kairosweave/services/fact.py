"""Fact ingest service: validated payload → DB insert + event receipts (N313/N314).

D15 pattern: pure orchestration, no direct SA. Commit at caller boundary.
TK308: one transaction per batch; rollback entire batch on any failure.
N314: fact.extraction_failed event receipt with retryable flag + bounded retry policy.
"""

from __future__ import annotations

from uuid import UUID

from kairosweave.domain.fact import FactExtractionError, FactPayload
from kairosweave.domain.fact_canon import fact_hash
from kairosweave.infra.db.models import FactRecord
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.infra.db.repositories.fact import FactRepository
from kairosweave.services.emit import emit

# N314: bounded retry constants for extraction failure channel
MAX_RETRIES: int = 3
RETRY_BACKOFF_BASE: float = 2.0  # seconds (geometric backoff: base^attempt)


class FactIngestService:
    """Orchestrate FactPayload → fact row + evidence spans + event receipt (N313/D15).

    Ingest contract:
      - Same (source_run_id, norm_hash) → idempotent DO NOTHING (append-only)
      - Evidence spans inserted for newly created facts only
      - Commit/rollback stays with caller (route or worker); never called here (TK308)
    """

    def __init__(
        self,
        fact_repo: FactRepository,
        event_repo: EventRepository,
    ) -> None:
        self._facts = fact_repo
        self._events = event_repo

    def ingest(
        self,
        payload: FactPayload,
        source_run_id: UUID,
        content_id: UUID | None = None,
    ) -> tuple[FactRecord, bool]:
        """Insert validated fact idempotent on (source_run_id, norm_hash) (N313/ST308).

        For new facts: inserts each evidence span via FactRepository.insert_evidence.
        Returns (fact_record, created); caller commits at boundary (TK308).
        """
        h = fact_hash(payload)

        from datetime import datetime

        valid_lower = datetime.fromisoformat(payload.valid_at)
        valid_upper = datetime.fromisoformat(payload.invalid_at) if payload.invalid_at else None

        # mentions that are valid UUIDs become entity_ids; non-UUID strings are label refs only
        entity_ids: list[UUID] = []
        for m in payload.mentions:
            try:
                entity_ids.append(UUID(m))
            except ValueError:
                pass

        record, created = self._facts.insert_fact(
            assertion=payload.assertion,
            norm_hash=h,
            status="raw",
            valid_range_lower=valid_lower,
            valid_range_upper=valid_upper,
            source_run_id=source_run_id,
            confidence=payload.confidence,
            entity_ids=entity_ids or None,
        )

        if created:
            if content_id is not None:
                # N322: only insert evidence when content_id is known; validate span offsets
                for span in payload.evidence_spans:
                    if not isinstance(span, dict) or "start" not in span or "end" not in span:
                        continue  # skip malformed spans missing required offset fields
                    self._facts.insert_evidence(
                        fact_id=record.id,
                        content_id=content_id,
                        span=span,
                    )

        return record, created

    def emit_failure(
        self,
        source_run_id: UUID,
        error: Exception,
        raw: str,
        attempt: int,
    ) -> None:
        """Persist extraction failure as append-only event receipt (N314).

        retryable=True when error is transient AND attempt < MAX_RETRIES.
        Caller uses retryable flag to decide whether to re-enqueue (worker loop).
        raw preview bounded to 256 chars to prevent large-blob events.
        """
        retryable = (
            isinstance(error, FactExtractionError)
            and error.retryable
            and attempt < MAX_RETRIES
        )
        emit(
            "fact.extraction_failed",
            {
                "source_run_id": str(source_run_id),
                "error": str(error),
                "raw_preview": raw[:256],
                "attempt": attempt,
                "retryable": retryable,
            },
            [str(source_run_id)],
            self._events,
        )
