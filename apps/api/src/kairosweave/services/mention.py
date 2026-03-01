"""Mention service: orchestrates extraction → entity resolution → idempotent persistence.

N513 / D15 pattern: pure orchestration; no direct SA access; domain-only imports.
TK13: deterministic extractor is always run; optional extractor composes additively.
"""

from __future__ import annotations

from uuid import UUID

from kairosweave.domain.mention import ExtractorProtocol, MentionCandidate, RegexExtractor
from kairosweave.infra.db.models import MentionRecord
from kairosweave.infra.db.repositories.entity import EntityRepository
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.infra.db.repositories.mention import MentionRepository
from kairosweave.services.entity import EntityCommandService


class MentionService:
    """Extract surface mentions from text and persist them idempotently.

    Pipeline (C1.T5):
      1. Run deterministic extractor (RegexExtractor) → candidates
      2. Optionally run additional extractor (e.g. LLM adapter)
      3. For each candidate: create_or_resolve entity via EntityCommandService
      4. Upsert mention via MentionRepository (ON CONFLICT DO NOTHING)
    """

    def __init__(
        self,
        mention_repo: MentionRepository,
        entity_repo: EntityRepository,
        event_repo: EventRepository,
        *,
        deterministic: ExtractorProtocol | None = None,
        optional: ExtractorProtocol | None = None,
        fuzzy_threshold: float = 0.3,
    ) -> None:
        self._mention = mention_repo
        self._entity_svc = EntityCommandService(entity_repo, event_repo, fuzzy_threshold)
        # TK13: always use deterministic baseline; optional composable adapter
        self._deterministic: ExtractorProtocol = deterministic or RegexExtractor()
        self._optional = optional

    def extract_and_persist(self, content_id: UUID, text: str) -> list[MentionRecord]:
        """Extract mentions from text, resolve entities, and persist idempotently.

        Returns list of persisted MentionRecord rows (existing or newly inserted).
        Re-processing the same (content_id, text) creates no duplicate rows (ST14).
        """
        candidates = self._deterministic.extract(text)
        if self._optional is not None:
            candidates = candidates + self._optional.extract(text)

        results: list[MentionRecord] = []
        for cand in candidates:
            entity_record = self._resolve_entity(cand)
            mention = MentionRecord(
                content_id=content_id,
                entity_id=entity_record.id,
                span_start=cand.span_start,
                span_end=cand.span_end,
                surface=cand.surface,
                confidence=cand.confidence,
                method=cand.method,
            )
            results.append(self._mention.upsert(mention))
        return results

    def _resolve_entity(self, cand: MentionCandidate):  # type: ignore[return]
        """Create-or-resolve entity for candidate; returns EntityRecord.

        Builds EntityIn-compatible payload from candidate fields.
        """
        from kairosweave.api.schemas import EntityIn

        entity_in = EntityIn.model_validate(
            {
                "@context": "https://schema.org",
                "@type": cand.entity_type,
                "props": cand.entity_props,
            }
        )
        record, _ = self._entity_svc.create_or_resolve(entity_in)
        return record
