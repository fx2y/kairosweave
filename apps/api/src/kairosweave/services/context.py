"""Context/Precedent query service: deterministic bundle assembly (N612/N613/HC4/C3E3/C3E4).

ContextService orchestrates:
  - bundle(spec): hybrid retrieval → citation-guarded items + cursor (N612)
  - precedent(spec): same core with time-decay + edge-pref bias (N613)

Pattern: pure orchestration, no direct SA (D15). Commit at caller boundary (TK308).
Reuse: FactRepository.find_hybrid_hits (N525) + repo evidence/neighbor seams + cursor codec (N615).
Citation guard: domain.citation.guard_evidence strips unbacked evidence (N614/TK310).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from kairosweave.api.schemas import (
    BundleEvidence,
    BundleItem,
    BundleNeighbor,
    BundleOut,
    BundleSpec,
    PrecedentSpec,
)
from kairosweave.domain.citation import guard_evidence
from kairosweave.domain.cursor import after_cursor, dec_cursor, enc_cursor
from kairosweave.domain.ranking import DEFAULT_WEIGHTS, RankWeights
from kairosweave.domain.sanitize import sanitize_json
from kairosweave.infra.db.repositories.fact import FactRepository


class ContextService:
    """Assemble deterministic context bundles for the query plane (N612/N613/HC4).

    Reuses FactRepository.find_hybrid_hits for ranked candidates.
    Citation guard applied before serialization (N614).
    Cursor encodes (score, upper_ts, id) for stable pagination (N615/TK311).
    """

    def __init__(self, fact_repo: FactRepository) -> None:
        self._facts = fact_repo

    # ------------------------------------------------------------------
    # N612: /context – deterministic bundle
    # ------------------------------------------------------------------

    def bundle(self, spec: BundleSpec) -> BundleOut:
        """Build hybrid context bundle for spec (N612/C3E3/HC4).

        Retrieves hybrid candidates, applies citation guard, encodes cursor.
        debug=True emits per-item channel contributions plus bundle diagnostics.
        """
        as_of = self._normalize_as_of(spec.as_of)
        weights = DEFAULT_WEIGHTS
        return self._assemble(
            self._sanitize_query(spec.q),
            q_emb=spec.q_emb,
            seed_ids=None,
            weights=weights,
            as_of=as_of,
            ef_search=spec.ef_search,
            k=spec.k,
            cursor=spec.cursor,
            debug=spec.debug,
            include_neighbors=spec.include_neighbors,
        )

    # ------------------------------------------------------------------
    # N613: /precedent – same core + bias knobs
    # ------------------------------------------------------------------

    def precedent(self, spec: PrecedentSpec) -> BundleOut:
        """Precedent query: same hybrid core + time-decay + edge-pref bias (N613/C3E4).

        Applies time_decay_weight and edge_pref_weight on top of DEFAULT_WEIGHTS.
        Normalizes weights so they still sum to 1.0.
        seed_ids: [spec.fact_id] if supplied (structural expansion anchor).
        """
        as_of = self._normalize_as_of(spec.as_of)
        w = DEFAULT_WEIGHTS
        # Apply bias: boost time + struct, scale down lex + sem proportionally
        bias_time = spec.time_decay_weight
        bias_struct = spec.edge_pref_weight
        remaining = max(0.0, 1.0 - bias_time - bias_struct)
        # Redistribute remaining to lex+sem proportionally from defaults
        lex_sem_total = w.w_lex + w.w_sem or 1.0
        w_biased = RankWeights(
            w_lex=round(w.w_lex / lex_sem_total * remaining, 6),
            w_sem=round(w.w_sem / lex_sem_total * remaining, 6),
            w_time=bias_time,
            w_struct=bias_struct,
        )

        seed_ids: list[UUID] = []
        if spec.fact_id is not None:
            seed_ids.append(spec.fact_id)

        trace_ids, trace_q = self._trace_anchor(spec.trace_id, as_of=as_of)
        seed_ids.extend(trace_ids)

        q = self._sanitize_query(spec.q) or (
            # If only fact_id supplied, use its assertion as q proxy for lex/sem channels
            self._assertion_for(spec.fact_id) if spec.fact_id else None
        )
        if q is None:
            q = self._sanitize_query(trace_q)

        return self._assemble(
            q,
            q_emb=spec.q_emb,
            seed_ids=seed_ids or None,
            weights=w_biased,
            as_of=as_of,
            ef_search=spec.ef_search,
            k=spec.k,
            cursor=spec.cursor,
            debug=spec.debug,
            include_neighbors=spec.include_neighbors,
        )

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _assemble(
        self,
        q: str | None,
        q_emb: list[float] | None,
        seed_ids: list[UUID] | None,
        weights: RankWeights,
        as_of: datetime | None,
        ef_search: int | None,
        k: int,
        cursor: str | None,
        debug: bool,
        include_neighbors: bool,
    ) -> BundleOut:
        """Core assembly: retrieve → filter by cursor → cap → build items → next cursor."""
        # Retrieve top candidates (over-fetch to allow cursor filtering)
        hits = self._facts.find_hybrid_hits(
            q_text=q,
            q_emb=q_emb,
            weights=weights,
            seed_ids=seed_ids,
            as_of=as_of,
            ef_search=ef_search,
            top_k=k + 1 if cursor is None else k * 2,  # slight over-fetch for cursor skip
        )

        # Apply cursor predicate (N615/ST319): skip rows not after cursor
        if cursor:
            try:
                cur_score, cur_upper_ts, cur_id = dec_cursor(cursor)
                hits = [
                    hit
                    for hit in hits
                    if after_cursor(
                        hit.score,
                        hit.upper_ts,
                        str(hit.fact_id),
                        cur_score,
                        cur_upper_ts,
                        cur_id,
                    )
                ]
            except ValueError:
                hits = []  # malformed cursor → empty page (safe default)

        # Cap to k
        page = hits[:k]
        has_more = len(hits) > k

        # Build BundleItems with citation-guarded evidence
        items: list[BundleItem] = []
        for hit in page:
            evidence_raw = self._facts.get_evidence(hit.fact_id)
            # Citation guard: only citation-backed evidence (N614/TK310)
            cited = guard_evidence(evidence_raw)
            evidence_models = [
                BundleEvidence(
                    content_id=UUID(ev["content_id"]),
                    span=ev["span"],
                    strength=ev["strength"],
                )
                for ev in cited
            ]

            neighbors: list[BundleNeighbor] = []
            if include_neighbors:
                neighbors = [
                    BundleNeighbor(fact_id=fid, rel=rel, weight=weight)
                    for fid, rel, weight in self._facts.get_neighbors(hit.fact_id)
                ]

            channel_debug = hit.channels.as_dict() if debug else {}
            items.append(
                BundleItem(
                    fact_id=hit.fact_id,
                    score=hit.score,
                    channels=channel_debug,
                    evidence=evidence_models,
                    neighbors=neighbors,
                )
            )

        # Encode next cursor from last item in page (N615/ST318)
        next_cursor: str | None = None
        if has_more and page:
            last = page[-1]
            next_cursor = enc_cursor(last.score, last.upper_ts, last.fact_id)

        debug_out = (
            {
                "weights": weights.as_debug(),
                "as_of": as_of.isoformat() if as_of is not None else None,
                "sem": {
                    "enabled": q_emb is not None,
                    "ef_search": ef_search,
                },
            }
            if debug
            else None
        )
        return BundleOut(items=items, next_cursor=next_cursor, debug=debug_out)

    def _assertion_for(self, fact_id: UUID) -> str | None:
        """Fetch assertion text for a fact (used as lex/sem proxy in precedent mode)."""
        record = self._facts.get_by_id(fact_id)
        return record.assertion if record else None

    def _trace_anchor(
        self,
        trace_id: UUID | None,
        *,
        as_of: datetime | None,
    ) -> tuple[list[UUID], str | None]:
        """Resolve PrecedentSpec.trace_id (= fact.source_run_id) into seed ids + lexical anchor.

        ADR-NS (N-C0-NS): trace_id here is source_run_id (run cohort grouping), NOT a C4
        decision-trace id. The C4 /traces API introduces a distinct TraceRecord.id.
        """
        if trace_id is None:
            return [], None
        records = self._facts.list_by_source_run_id(trace_id, as_of=as_of)
        if not records:
            return [], None
        return [record.id for record in records], " ".join(
            record.assertion for record in records[:4]
        )

    def _sanitize_query(self, value: str | None) -> str | None:
        """Strip hostile Unicode/null bytes so schema-valid strings stay query-safe."""
        if value is None:
            return None
        cleaned = str(sanitize_json(value)).strip()
        return cleaned or None

    def _normalize_as_of(self, value: datetime | None) -> datetime | None:
        """Canonicalize as_of to UTC so DB adapters never see extreme offsets."""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)
