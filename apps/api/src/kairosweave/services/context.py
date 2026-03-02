"""Context/Precedent query service: deterministic bundle assembly (N612/N613/HC4/C3E3/C3E4).

ContextService orchestrates:
  - bundle(spec): hybrid retrieval → citation-guarded items + cursor (N612)
  - precedent(spec): same core with time-decay + edge-pref bias (N613)

Pattern: pure orchestration, no direct SA (D15). Commit at caller boundary (TK308).
Reuse: FactRepository.find_hybrid (N525) + get_evidence + cursor codec (N615).
Citation guard: domain.citation.guard_evidence strips unbacked evidence (N614/TK310).
"""

from __future__ import annotations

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
from kairosweave.infra.db.repositories.fact import FactRepository


class ContextService:
    """Assemble deterministic context bundles for the query plane (N612/N613/HC4).

    Reuses FactRepository.find_hybrid for ranked candidates.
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

        Retrieves find_hybrid candidates, applies citation guard, encodes cursor.
        debug=True emits channel weights in BundleOut.debug (C3V5).
        """
        weights = DEFAULT_WEIGHTS
        return self._assemble(
            spec.q,
            seed_ids=None,
            weights=weights,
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

        seed_ids: list[UUID] | None = None
        if spec.fact_id is not None:
            seed_ids = [spec.fact_id]

        q = spec.q or (
            # If only fact_id supplied, use its assertion as q proxy for lex/sem channels
            self._assertion_for(spec.fact_id) if spec.fact_id else None
        )

        return self._assemble(
            q,
            seed_ids=seed_ids,
            weights=w_biased,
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
        seed_ids: list[UUID] | None,
        weights: RankWeights,
        k: int,
        cursor: str | None,
        debug: bool,
        include_neighbors: bool,
    ) -> BundleOut:
        """Core assembly: retrieve → filter by cursor → cap → build items → next cursor."""
        # Retrieve top candidates (over-fetch to allow cursor filtering)
        candidates = self._facts.find_hybrid(
            q_text=q,
            weights=weights,
            seed_ids=seed_ids,
            top_k=k + 1 if cursor is None else k * 2,  # slight over-fetch for cursor skip
        )

        # Apply cursor predicate (N615/ST319): skip rows not after cursor
        if cursor:
            try:
                cur_score, cur_upper_ts, cur_id = dec_cursor(cursor)
                upper_nullable, _ = self._facts._fetch_fact_epochs([fid for fid, _ in candidates])
                candidates = [
                    (fid, score)
                    for fid, score in candidates
                    if after_cursor(
                        score,
                        upper_nullable.get(fid),
                        str(fid),
                        cur_score,
                        cur_upper_ts,
                        cur_id,
                    )
                ]
            except ValueError:
                candidates = []  # malformed cursor → empty page (safe default)

        # Cap to k
        page = candidates[:k]
        has_more = len(candidates) > k

        # Fetch epochs for cursor encoding of last item
        page_ids = [fid for fid, _ in page]
        upper_nullable_page, _ = self._facts._fetch_fact_epochs(page_ids) if page_ids else ({}, {})

        # Build BundleItems with citation-guarded evidence
        items: list[BundleItem] = []
        for fid, score in page:
            evidence_raw = self._fetch_evidence_raw(fid)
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
                neighbors = self._fetch_neighbors(fid)

            channel_debug = weights.as_debug() if debug else {}
            items.append(
                BundleItem(
                    fact_id=fid,
                    score=score,
                    channels={
                        k_: v
                        for k_, v in channel_debug.items()
                        if k_ != "version" and isinstance(v, float)
                    },
                    evidence=evidence_models,
                    neighbors=neighbors,
                )
            )

        # Encode next cursor from last item in page (N615/ST318)
        next_cursor: str | None = None
        if has_more and page:
            last_id, last_score = page[-1]
            last_upper = upper_nullable_page.get(last_id)
            next_cursor = enc_cursor(last_score, last_upper, last_id)

        debug_out = weights.as_debug() if debug else None
        return BundleOut(items=items, next_cursor=next_cursor, debug=debug_out)

    def _assertion_for(self, fact_id: UUID) -> str | None:
        """Fetch assertion text for a fact (used as lex/sem proxy in precedent mode)."""
        record = self._facts.get_by_id(fact_id)
        return record.assertion if record else None

    def _fetch_evidence_raw(self, fact_id: UUID) -> list[dict]:
        """Fetch evidence spans via raw SQL to avoid JSONB PK unhashability (D51/C28).

        ORM loading of FactEvidenceRecord fails when span (JSONB) is a PK component
        because dicts are unhashable in SQLAlchemy's identity map. Raw SQL avoids this.
        """
        from sqlalchemy import text as _text

        rows = self._facts._session.execute(
            _text(
                "SELECT content_id::text, span, strength FROM fact_evidence WHERE fact_id = :fid"
            ),
            {"fid": str(fact_id)},
        ).fetchall()
        return [
            {"content_id": str(r[0]) if r[0] else None, "span": r[1], "strength": float(r[2])}
            for r in rows
        ]

    def _fetch_neighbors(self, fact_id: UUID) -> list[BundleNeighbor]:
        """Fetch immediate fact_rel neighbors for struct context."""
        from sqlalchemy import text as _text

        rows = self._facts._session.execute(
            _text("SELECT dst, rel, weight FROM fact_rel WHERE src = :fid LIMIT 20"),
            {"fid": str(fact_id)},
        ).fetchall()
        return [
            BundleNeighbor(fact_id=UUID(str(r[0])), rel=str(r[1]), weight=float(r[2])) for r in rows
        ]
