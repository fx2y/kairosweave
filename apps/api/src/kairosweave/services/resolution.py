"""Resolution graph service: judge edge ingest, synthesis, acyclic check (N412/N421/N422).

ResolutionService orchestrates:
  - ingest_judge_edge: validate+persist judge output as fact_rel (N412/N4122)
  - synthesize: create derived fact(synthesized) + derived_from lineage edges (N421/N4211)
  - check_acyclic: delegate to repo CYCLE CTE (N422)

Pattern: pure orchestration, no direct SA (D15). Commit at caller boundary (TK308).
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from kairosweave.domain.fact import FactPayload
from kairosweave.domain.fact_canon import fact_hash
from kairosweave.domain.resolution import JudgeEdgePayload
from kairosweave.infra.db.models import FactRecord, FactRelRecord
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.infra.db.repositories.fact import FactRepository
from kairosweave.services.emit import emit


class ResolutionService:
    """Orchestrate resolution graph operations (N412/N421/N422/D15/TK308).

    All writes are append-only; caller owns tx boundary (TK308).
    ingest_judge_edge and synthesize both emit event receipts.
    """

    def __init__(
        self,
        fact_repo: FactRepository,
        event_repo: EventRepository,
    ) -> None:
        self._facts = fact_repo
        self._events = event_repo

    # ------------------------------------------------------------------
    # N412: Judge edge ingestion
    # ------------------------------------------------------------------

    def ingest_judge_edge(self, payload: JudgeEdgePayload) -> FactRelRecord:
        """Persist judge edge → fact_rel append-only; emit receipt (N412/N4122).

        Reuses FactRepository.insert_rel (ON CONFLICT DO NOTHING idempotency).
        weight = payload.confidence; reason JSONB = full judge reason dict (ST311).
        """
        record = self._facts.insert_rel(
            src=payload.src,
            dst=payload.dst,
            rel=payload.rel,
            weight=payload.confidence,
            reason=dict(payload.reason),
        )
        emit(
            "fact.edge_judged",
            {
                "src": str(payload.src),
                "dst": str(payload.dst),
                "rel": payload.rel,
                "confidence": payload.confidence,
            },
            [str(payload.src), str(payload.dst)],
            self._events,
        )
        return record

    # ------------------------------------------------------------------
    # N421: Synthesis fact rows
    # ------------------------------------------------------------------

    def synthesize(
        self,
        assertion: str,
        parent_ids: list[UUID],
        source_run_id: UUID,
        valid_range_lower: datetime,
        valid_range_upper: datetime | None = None,
        confidence: float = 0.5,
        entity_ids: list[UUID] | None = None,
        reason_summary: str = "synthesis",
    ) -> tuple[FactRecord, bool]:
        """Create synthesized fact + derived_from edges to all parents (N421/N4211).

        Append-only: never mutates parent rows (TK302 / N4211).
        norm_hash computed from FactPayload canonical form → idempotent re-synthesis.
        derived_from edges created for all parents on first creation only.
        Emits fact.synthesized receipt.
        """
        # Build canonical payload for stable norm_hash (reuse fact_canon path)
        payload = FactPayload(
            assertion=assertion,
            valid_at=valid_range_lower.isoformat(),
            invalid_at=valid_range_upper.isoformat() if valid_range_upper else None,
            mentions=[str(e) for e in (entity_ids or [])],
            confidence=confidence,
            evidence_spans=[],
        )
        h = fact_hash(payload)

        record, created = self._facts.insert_fact(
            assertion=assertion,
            norm_hash=h,
            status="synthesized",
            valid_range_lower=valid_range_lower,
            valid_range_upper=valid_range_upper,
            source_run_id=source_run_id,
            confidence=confidence,
            entity_ids=entity_ids,
        )

        if created:
            # N4211: all parent ids → derived_from edges for full traceability
            for parent_id in parent_ids:
                self._facts.insert_rel(
                    src=record.id,
                    dst=parent_id,
                    rel="derived_from",
                    weight=1.0,
                    reason={"why": reason_summary, "signals": []},
                )
            emit(
                "fact.synthesized",
                {
                    "fact_id": str(record.id),
                    "parent_ids": [str(p) for p in parent_ids],
                    "source_run_id": str(source_run_id),
                },
                [str(record.id)] + [str(p) for p in parent_ids],
                self._events,
            )

        return record, created

    # ------------------------------------------------------------------
    # N422: Acyclic invariant check
    # ------------------------------------------------------------------

    def check_acyclic(self) -> bool:
        """Return True if supersedes graph is acyclic (N422); delegates to repo CTE."""
        return self._facts.check_supersedes_acyclic()
