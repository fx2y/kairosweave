"""Fact repository: temporal read/write seams for the fact plane.

Covers N221/N222/N411/N413/N422/N521-N525.
"""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from kairosweave.infra.db.models import FactRecord, FactRelRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from kairosweave.domain.ranking import HybridHit, RankWeights


class FactRepository:
    """Persistence adapter for the fact aggregate (N221/D15/D16).

    All SQL stays here; service layer is orchestration-only.
    Temporal semantics: valid_range uses tstzrange with @> operator.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    # ------------------------------------------------------------------
    # N2211: Write API
    # ------------------------------------------------------------------

    def insert_fact(
        self,
        assertion: str,
        norm_hash: bytes,
        status: str,
        valid_range_lower: datetime,
        valid_range_upper: datetime | None,
        source_run_id: UUID,
        confidence: float = 0.5,
        entity_ids: list[UUID] | None = None,
    ) -> tuple[FactRecord, bool]:
        """Insert fact idempotent on (source_run_id, norm_hash).

        Returns (record, created). Duplicate ingest = DO NOTHING (append-only).
        valid_range_upper=None → open upper bound [lower,).
        """
        upper = valid_range_upper.isoformat() if valid_range_upper else None
        upper_sql = f"'{upper}'" if upper else "NULL"
        range_expr = f"tstzrange('{valid_range_lower.isoformat()}', {upper_sql})"

        eids_sql = (
            "ARRAY[" + ",".join(f"'{str(e)}'::uuid" for e in (entity_ids or [])) + "]::uuid[]"
            if entity_ids
            else "'{}'::uuid[]"
        )
        result = self._session.execute(
            text(
                f"""
                WITH ins AS (
                    INSERT INTO fact(assertion, norm_hash, status, valid_range,
                                    source_run_id, confidence, entity_ids)
                    VALUES (:assertion, :norm_hash, CAST(:status AS fact_status),
                            {range_expr}, :source_run_id, :confidence, {eids_sql})
                    ON CONFLICT (source_run_id, norm_hash) DO NOTHING
                    RETURNING id, TRUE AS created
                )
                SELECT id, created FROM ins
                UNION ALL
                SELECT f.id, FALSE AS created
                FROM fact f
                WHERE f.source_run_id = :source_run_id AND f.norm_hash = :norm_hash
                  AND NOT EXISTS (SELECT 1 FROM ins)
                LIMIT 1
                """
            ),
            {
                "assertion": assertion,
                "norm_hash": norm_hash,
                "status": status,
                "source_run_id": str(source_run_id),
                "confidence": confidence,
            },
        )
        row = result.one()
        fact_id: UUID = row[0]
        created: bool = bool(row[1])
        record = self._session.get(FactRecord, fact_id)
        assert record is not None
        return record, created

    def insert_evidence(
        self,
        fact_id: UUID,
        content_id: UUID | None,
        span: dict[str, Any],
        strength: float = 1.0,
    ) -> None:
        """Insert evidence span; ON CONFLICT DO NOTHING (idempotent, append-only)."""
        self._session.execute(
            text(
                "INSERT INTO fact_evidence(fact_id, content_id, span, strength)"
                " VALUES (:fid, :cid, CAST(:span AS jsonb), :strength)"
                " ON CONFLICT (fact_id, content_id, span) DO NOTHING"
            ),
            {
                "fid": str(fact_id),
                "cid": str(content_id) if content_id else None,
                "span": json.dumps(span),
                "strength": strength,
            },
        )

    def insert_rel(
        self,
        src: UUID,
        dst: UUID,
        rel: str,
        weight: float = 1.0,
        reason: dict[str, Any] | None = None,
    ) -> FactRelRecord:
        """Append-only directed relation; ON CONFLICT DO NOTHING."""
        self._session.execute(
            text(
                "INSERT INTO fact_rel(src, dst, rel, weight, reason)"
                " VALUES (:src, :dst, :rel, :weight, CAST(:reason AS jsonb))"
                " ON CONFLICT (src, dst, rel) DO NOTHING"
            ),
            {
                "src": str(src),
                "dst": str(dst),
                "rel": rel,
                "weight": weight,
                "reason": json.dumps(reason or {}),
            },
        )
        return self._session.scalars(
            select(FactRelRecord).where(
                FactRelRecord.src == src,
                FactRelRecord.dst == dst,
                FactRelRecord.rel == rel,
            )
        ).one()

    # ------------------------------------------------------------------
    # N2212: Read API (temporal queries)
    # ------------------------------------------------------------------

    def get_by_id(self, fact_id: UUID) -> FactRecord | None:
        return self._session.get(FactRecord, fact_id)

    @staticmethod
    def _as_of_iso(as_of: datetime | None) -> str | None:
        return as_of.isoformat() if as_of is not None else None

    def list_as_of(self, ts: datetime) -> list[FactRecord]:
        """Return facts whose valid_range @> ts; ordered by created_at, id (deterministic)."""
        return list(
            self._session.scalars(
                select(FactRecord)
                .where(text("valid_range @> CAST(:ts AS timestamptz)"))
                .params(ts=ts.isoformat())
                .order_by(FactRecord.created_at, FactRecord.id)
            ).all()
        )

    def list_range(self, lower: datetime, upper: datetime) -> list[FactRecord]:
        """Return facts whose valid_range overlaps [lower, upper) (range scan)."""
        overlap = "valid_range && tstzrange(CAST(:lo AS timestamptz), CAST(:hi AS timestamptz))"
        return list(
            self._session.scalars(
                select(FactRecord)
                .where(text(overlap))
                .params(lo=lower.isoformat(), hi=upper.isoformat())
            ).all()
        )

    def list_current(self) -> list[FactRecord]:
        """Return facts currently valid via fact_current view (N222/ST306)."""
        rows = self._session.execute(text("SELECT id FROM fact_current")).fetchall()
        ids = [r[0] for r in rows]
        if not ids:
            return []
        return list(self._session.scalars(select(FactRecord).where(FactRecord.id.in_(ids))).all())

    def list_by_source_run_id(
        self,
        source_run_id: UUID,
        *,
        as_of: datetime | None = None,
    ) -> list[FactRecord]:
        """Return facts sharing a source_run_id; optionally time-sliced by valid_range."""
        stmt = (
            select(FactRecord)
            .where(FactRecord.source_run_id == source_run_id)
            .order_by(FactRecord.created_at, FactRecord.id)
        )
        if as_of is not None:
            stmt = stmt.where(text("valid_range @> CAST(:as_of AS timestamptz)")).params(
                as_of=self._as_of_iso(as_of)
            )
        return list(self._session.scalars(stmt).all())

    def get_evidence(self, fact_id: UUID) -> list[dict[str, Any]]:
        """Fetch evidence via raw SQL; never ORM-load JSONB PK rows (C47)."""
        rows = self._session.execute(
            text("SELECT content_id::text, span, strength FROM fact_evidence WHERE fact_id = :fid"),
            {"fid": str(fact_id)},
        ).fetchall()
        return [
            {"content_id": str(r[0]) if r[0] else None, "span": r[1], "strength": float(r[2])}
            for r in rows
        ]

    def get_neighbors(self, fact_id: UUID, *, limit: int = 20) -> list[tuple[UUID, str, float]]:
        rows = self._session.execute(
            text(
                "SELECT dst, rel, weight"
                " FROM fact_rel"
                " WHERE src = :fid"
                " ORDER BY weight DESC, dst ASC"
                " LIMIT :lim"
            ),
            {"fid": str(fact_id), "lim": limit},
        ).fetchall()
        return [(UUID(str(r[0])), str(r[1]), float(r[2])) for r in rows]

    # ------------------------------------------------------------------
    # N411: Candidate generation – high-recall overlap + similarity
    # ------------------------------------------------------------------

    def find_candidates(
        self,
        fact_id: UUID,
        q: str | None = None,
        emb: list[float] | None = None,
        sem_min: float = 0.7,
        limit: int = 200,
    ) -> list[UUID]:
        """High-recall candidate pool for resolution graph (N411/ST310/TK307).

        Cheap overlap gates (N4111): entity_ids && + valid_range && applied first.
        Semantic gate (N4112, OR): assertion trigram % :q OR cosine(emb) > sem_min.
        When neither q nor emb supplied: overlap gates alone (broad recall mode).
        Cap: limit=200 (TK307). Order: deterministic by f2.id.
        Reuse: set_limit pattern from entity.find_by_alias_fuzzy (A0106).
        """
        # Build semantic gate clause (N4112); emb column is now vector(1536) per N511
        if q is not None and emb is not None:
            sim_clause = "(f2.assertion % :q OR 1-(f2.emb <=> CAST(:emb AS vector)) > :sem_min)"
        elif q is not None:
            sim_clause = "f2.assertion % :q"
        elif emb is not None:
            sim_clause = "1-(f2.emb <=> CAST(:emb AS vector)) > :sem_min"
        else:
            sim_clause = "TRUE"

        sql = f"""
            SELECT f2.id
            FROM fact f1
            JOIN fact f2 ON f1.id <> f2.id
            WHERE f1.id = :fid
              AND f1.valid_range && f2.valid_range
              AND f1.entity_ids && f2.entity_ids
              AND {sim_clause}
            ORDER BY f2.id
            LIMIT :lim
        """  # noqa: S608 – no user input in clause interpolation; sim_clause is code-generated

        params: dict[str, Any] = {"fid": str(fact_id), "lim": limit, "sem_min": sem_min}
        if q is not None:
            # set_limit scopes trigram threshold for this session (reuse entity pattern A0106)
            self._session.execute(text("SELECT set_limit(CAST(:t AS real))"), {"t": 0.3})
            params["q"] = q
        if emb is not None:
            params["emb"] = f"[{','.join(str(v) for v in emb)}]"

        rows = self._session.execute(text(sql), params).fetchall()
        return [UUID(str(r[0])) for r in rows]

    # ------------------------------------------------------------------
    # N413: Derived status projection (read-only)
    # ------------------------------------------------------------------

    def get_derived_status(self, fact_id: UUID) -> str | None:
        """Project derived status from incoming fact_rel edges (N413/N4131/TK302).

        Precedence: superseded > contradicted > corroborated > stored_status.
        Uses CASE/EXISTS for single-round-trip deterministic projection.
        Returns None when fact_id does not exist.
        Anti-pattern: never UPDATE fact.status in-place (TK302).
        """
        row = self._session.execute(
            text(
                """
                SELECT
                    CASE
                        WHEN EXISTS (
                            SELECT 1 FROM fact_rel WHERE dst = :fid AND rel = 'supersedes'
                        ) THEN 'superseded'
                        WHEN EXISTS (
                            SELECT 1 FROM fact_rel WHERE dst = :fid AND rel = 'contradicts'
                        ) THEN 'contradicted'
                        WHEN EXISTS (
                            SELECT 1 FROM fact_rel WHERE dst = :fid AND rel = 'corroborates'
                        ) THEN 'corroborated'
                        ELSE (SELECT status::text FROM fact WHERE id = :fid)
                    END
                """
            ),
            {"fid": str(fact_id)},
        ).scalar_one_or_none()
        return str(row) if row is not None else None

    # ------------------------------------------------------------------
    # N422: Acyclic supersession invariant
    # ------------------------------------------------------------------

    def check_supersedes_acyclic(self) -> bool:
        """Return True if supersedes graph is acyclic; False on cycle detected (N422/ST312).

        Uses PG 14+ CYCLE clause (PG 18 per D3) for efficient cycle detection.
        Reuse: resolve_canonical cycle guard style (A0109/N422 anchor).
        """
        row = self._session.execute(
            text(
                """
                WITH RECURSIVE walk AS (
                    SELECT src, dst FROM fact_rel WHERE rel = 'supersedes'
                    UNION ALL
                    SELECT walk.src, r.dst
                    FROM walk
                    JOIN fact_rel r ON r.src = walk.dst AND r.rel = 'supersedes'
                ) CYCLE dst SET is_cycle USING cycle_path
                SELECT 1 FROM walk WHERE is_cycle LIMIT 1
                """
            )
        ).fetchone()
        return row is None  # None = no cycle row found → graph is acyclic

    # ------------------------------------------------------------------
    # N511: Semantic channel – ef_search knob
    # ------------------------------------------------------------------

    def set_hnsw_ef_search(self, ef: int = 64) -> None:
        """SET LOCAL hnsw.ef_search for current transaction (N511/ST314).

        Must be called within an explicit transaction before semantic queries.
        SET LOCAL scopes to current tx; rolled back automatically on tx end.
        """
        self._session.execute(text(f"SET LOCAL hnsw.ef_search = {int(ef)}"))  # noqa: S608 - ef is validated int from app layer

    # ------------------------------------------------------------------
    # N521: Lexical channel – FTS retrieval path
    # ------------------------------------------------------------------

    @staticmethod
    def _finite_scores(scores: dict[UUID, float]) -> dict[UUID, float]:
        """Drop NaN/Inf channel values to keep score ABI always numeric."""
        return {uid: score for uid, score in scores.items() if math.isfinite(score)}

    def find_candidates_lex(
        self,
        q_text: str,
        top_k: int = 50,
        *,
        as_of: datetime | None = None,
    ) -> list[tuple[UUID, float]]:
        """Lexical candidate retrieval via FTS (N521/ST315/TK: pin english config).

        Uses websearch_to_tsquery('english', ...) + ts_rank_cd on generated fts column.
        english config must match to_tsvector config in generated column (TK).
        Returns list of (fact_id, lex_score) ordered by score DESC; capped at top_k.
        """
        as_of_sql = " AND f.valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        params: dict[str, Any] = {"qtxt": q_text, "k": top_k}
        if as_of is not None:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(
            text(
                f"""
                WITH q AS (SELECT websearch_to_tsquery('english', :qtxt) tsq)
                SELECT f.id, ts_rank_cd(f.fts, q.tsq) lex
                FROM fact f, q
                WHERE f.fts @@ q.tsq{as_of_sql}
                ORDER BY lex DESC
                LIMIT :k
                """
            ),
            params,
        ).fetchall()
        return [(UUID(str(r[0])), float(r[1])) for r in rows]

    # ------------------------------------------------------------------
    # N522: Semantic channel – HNSW vector similarity
    # ------------------------------------------------------------------

    def find_candidates_sem(
        self,
        q_emb: list[float],
        top_k: int = 50,
        *,
        as_of: datetime | None = None,
    ) -> list[tuple[UUID, float]]:
        """Semantic candidate retrieval via HNSW cosine distance (N522).

        Uses pgvector <=> operator (lower distance = higher similarity).
        Returns (fact_id, similarity) where similarity = 1 - distance; capped at top_k.
        Filter: WHERE emb IS NOT NULL (facts without embedding are skipped).
        Call set_hnsw_ef_search() before invoking for accuracy tuning (N511).
        """
        # Zero vectors make cosine distance undefined (NaN) in pgvector.
        if not any(value != 0.0 for value in q_emb):
            return []
        emb_str = f"[{','.join(str(v) for v in q_emb)}]"
        as_of_sql = " AND valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        params: dict[str, Any] = {"emb": emb_str, "k": top_k}
        if as_of is not None:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(
            text(
                f"""
                SELECT id, 1.0 - (emb <=> CAST(:emb AS vector)) AS sim
                FROM fact
                WHERE emb IS NOT NULL{as_of_sql}
                ORDER BY emb <=> CAST(:emb AS vector)
                LIMIT :k
                """
            ),
            params,
        ).fetchall()
        return [
            (UUID(str(r[0])), float(r[1]))
            for r in rows
            if r[1] is not None and math.isfinite(float(r[1]))
        ]

    # ------------------------------------------------------------------
    # N523: Fuzzy channel – trigram similarity fallback
    # ------------------------------------------------------------------

    def find_candidates_fuz(
        self,
        q_text: str,
        threshold: float = 0.3,
        top_k: int = 50,
        *,
        as_of: datetime | None = None,
    ) -> list[tuple[UUID, float]]:
        """Fuzzy trigram candidate retrieval (N523/ST316/TK313).

        SET LOCAL pg_trgm.similarity_threshold scopes threshold to current tx (TK313).
        CAST(:t AS real) required: set_limit rejects float8 (TK313).
        Returns (fact_id, similarity) ordered by similarity DESC; capped at top_k.
        """
        self._session.execute(
            text(f"SET LOCAL pg_trgm.similarity_threshold = {float(threshold)}"),  # noqa: S608 – threshold is a Python float literal
        )
        as_of_sql = " AND valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        params: dict[str, Any] = {"qtxt": q_text, "k": top_k}
        if as_of is not None:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(
            text(
                f"""
                SELECT id, similarity(assertion, :qtxt) sim
                FROM fact
                WHERE assertion % :qtxt{as_of_sql}
                ORDER BY sim DESC
                LIMIT :k
                """
            ),
            params,
        ).fetchall()
        return [(UUID(str(r[0])), float(r[1])) for r in rows]

    # ------------------------------------------------------------------
    # N524: Structural channel – recursive fact_rel expansion
    # ------------------------------------------------------------------

    def find_candidates_struct(
        self,
        seed_ids: list[UUID],
        depth: int = 2,
        top_k: int = 50,
        decay: float = 0.5,
        *,
        as_of: datetime | None = None,
    ) -> list[tuple[UUID, float]]:
        """Structural candidate expansion via recursive fact_rel traversal (N524).

        Recursive CTE: from seed_ids follows fact_rel src→dst edges up to `depth` hops.
        Score: accumulated rel.weight * decay^(hops-1); GROUP BY id taking MAX score.
        Excludes seed_ids from output (seeds already ranked by text/vector channels).
        decay: per-hop weight decay factor (default 0.5 → halved each hop).
        Returns (fact_id, struct_score) ordered by score DESC; capped at top_k.
        Empty seed_ids → empty list immediately (no DB round-trip).
        """
        if not seed_ids:
            return []
        # Seeds are code-generated UUIDs only – no user input interpolated (C40 pattern).
        seeds_arr = "ARRAY[" + ",".join(f"'{s!s}'::uuid" for s in seed_ids) + "]::uuid[]"
        as_of_walk_sql = " AND f.valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        as_of_out_sql = " AND fo.valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        sql = f"""
            WITH RECURSIVE walk(id, hops, acc) AS (
                SELECT r.dst, 1, r.weight
                FROM fact_rel r
                JOIN fact f ON f.id = r.dst
                WHERE r.src = ANY({seeds_arr})
                {as_of_walk_sql}
                UNION ALL
                SELECT r.dst, w.hops + 1, w.acc * r.weight * :decay
                FROM walk w
                JOIN fact_rel r ON r.src = w.id
                JOIN fact f ON f.id = r.dst
                WHERE w.hops < :depth
                {as_of_walk_sql}
            )
            SELECT walk.id, MAX(acc) struct_score
            FROM walk
            JOIN fact fo ON fo.id = walk.id
            WHERE NOT (walk.id = ANY({seeds_arr}))
            {as_of_out_sql}
            GROUP BY walk.id
            ORDER BY struct_score DESC
            LIMIT :k
        """  # noqa: S608 – seeds_arr is code-generated from UUID objects only
        params: dict[str, Any] = {"depth": depth, "decay": decay, "k": top_k}
        if as_of is not None:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(text(sql), params).fetchall()
        return [(UUID(str(r[0])), float(r[1])) for r in rows]

    # ------------------------------------------------------------------
    # N525: Hybrid channel merge + deterministic ranking
    # ------------------------------------------------------------------

    def _fetch_fact_epochs(
        self, ids: list[UUID]
    ) -> tuple[dict[UUID, float | None], dict[UUID, float]]:
        """Fetch upper(valid_range) epoch (nullable) + COALESCE(upper, now()) per fact.

        Returns (upper_nullable_map, coalesce_map):
          - upper_nullable_map: None for open-ended facts (used for sort tie-break NULLS LAST).
          - coalesce_map: COALESCE(upper, now()) as epoch float (used for time scoring).
        """
        if not ids:
            return {}, {}
        ids_arr = "ARRAY[" + ",".join(f"'{i!s}'::uuid" for i in ids) + "]::uuid[]"
        rows = self._session.execute(
            text(
                f"""
                SELECT id,
                       EXTRACT(EPOCH FROM upper(valid_range)) AS upper_epoch,
                       EXTRACT(EPOCH FROM COALESCE(upper(valid_range), now())) AS coalesce_epoch
                FROM fact
                WHERE id = ANY({ids_arr})
                """
            )
        ).fetchall()
        upper_nullable: dict[UUID, float | None] = {}
        coalesce_map: dict[UUID, float] = {}
        for r in rows:
            uid = UUID(str(r[0]))
            upper_nullable[uid] = float(r[1]) if r[1] is not None else None
            coalesce_map[uid] = float(r[2])
        return upper_nullable, coalesce_map

    @staticmethod
    def _norm01(scores: dict[UUID, float]) -> dict[UUID, float]:
        """Min-max normalize scores to [0,1] (TK305). Equal values → all 1.0."""
        if not scores:
            return {}
        lo, hi = min(scores.values()), max(scores.values())
        if hi == lo:
            return {k: 1.0 for k in scores}
        span = hi - lo
        return {k: (v - lo) / span for k, v in scores.items()}

    def find_hybrid_hits(
        self,
        q_text: str | None = None,
        q_emb: list[float] | None = None,
        weights: RankWeights | None = None,
        seed_ids: list[UUID] | None = None,
        as_of: datetime | None = None,
        ef_search: int | None = None,
        top_k: int = 50,
        fuz_threshold: float = 0.3,
        struct_depth: int = 2,
    ) -> list[HybridHit]:
        """Hybrid channel fusion with deterministic ranking (N525/TK305/TK306/ST317).

        Channels:
          - lex  (q_text): FTS ts_rank_cd via find_candidates_lex
          - fuz  (q_text): trigram similarity via find_candidates_fuz; folds into lex score
            via per-fact MAX so w_lex covers both FTS and fuzzy fallback
          - sem  (q_emb): HNSW cosine similarity via find_candidates_sem
          - struct (union of lex+fuz+sem candidates + seed_ids): fact_rel expansion via
            find_candidates_struct

        Normalization: each channel score normalized to [0,1] min-max before weighting (TK305).
        Time: COALESCE(upper(valid_range), now()) epoch normalized to [0,1] as time score.
        Score: w_lex*lex_n + w_sem*sem_n + w_time*time_n + w_struct*struct_n.
        Sort: score DESC, upper(valid_range) DESC NULLS LAST, id ASC (TK306).
        Channels with missing inputs (q_text=None → lex+fuz skipped; q_emb=None → sem skipped).
        """
        from kairosweave.domain.ranking import (  # noqa: I001,PLC0415
            DEFAULT_WEIGHTS,
            ChannelBreakdown,
            HybridHit,
            RankWeights as _RW,
        )

        w: _RW = weights if weights is not None else DEFAULT_WEIGHTS

        lex_raw: dict[UUID, float] = {}
        fuz_raw: dict[UUID, float] = {}
        sem_raw: dict[UUID, float] = {}
        active_seeds = seed_ids or []

        if q_text:
            lex_raw = self._finite_scores(
                dict(self.find_candidates_lex(q_text, top_k, as_of=as_of))
            )
            fuz_raw = self._finite_scores(
                dict(self.find_candidates_fuz(q_text, fuz_threshold, top_k, as_of=as_of))
            )
        if q_emb:
            if ef_search is not None:
                self.set_hnsw_ef_search(ef_search)
            sem_raw = self._finite_scores(dict(self.find_candidates_sem(q_emb, top_k, as_of=as_of)))

        # Struct seeds: union of all text/vector candidates + caller-supplied seeds
        struct_seeds: list[UUID] = list({*lex_raw, *fuz_raw, *sem_raw, *active_seeds})
        struct_raw = self._finite_scores(
            dict(self.find_candidates_struct(struct_seeds, struct_depth, top_k, as_of=as_of))
        )

        all_ids: set[UUID] = {*lex_raw, *fuz_raw, *sem_raw, *struct_raw}
        if not all_ids:
            return []

        # Fold fuz into lex via per-fact MAX (lex covers FTS + trigram fallback)
        lex_combined = {uid: max(lex_raw.get(uid, 0.0), fuz_raw.get(uid, 0.0)) for uid in all_ids}

        # Fetch temporal data for time scoring + sort tie-break
        upper_nullable, coalesce_epochs = self._fetch_fact_epochs(list(all_ids))

        # Normalize all channels to [0,1] (TK305)
        lex_n = self._norm01(lex_combined)
        sem_n = self._norm01(sem_raw)
        time_n = self._norm01(coalesce_epochs)
        struct_n = self._norm01(struct_raw)

        channel_map = {
            uid: ChannelBreakdown(
                lex=w.w_lex * lex_n.get(uid, 0.0),
                sem=w.w_sem * sem_n.get(uid, 0.0),
                time=w.w_time * time_n.get(uid, 0.0),
                struct=w.w_struct * struct_n.get(uid, 0.0),
            )
            for uid in all_ids
        }
        score_map = {uid: channel_map[uid].total for uid in all_ids}

        # Deterministic sort: score DESC, upper(valid_range) DESC NULLS LAST, id ASC (TK306)
        def _sort_key(uid: UUID) -> tuple[float, float, str]:
            upper = upper_nullable.get(uid)
            # None → NULLS LAST in DESC = treat as -inf so it sorts after real values
            upper_sort = upper if upper is not None else float("-inf")
            return (-score_map[uid], -upper_sort, str(uid))

        sorted_ids = sorted(all_ids, key=_sort_key)[:top_k]
        return [
            HybridHit(
                fact_id=uid,
                score=score_map[uid],
                upper_ts=upper_nullable.get(uid),
                channels=channel_map[uid],
            )
            for uid in sorted_ids
        ]

    def find_hybrid(
        self,
        q_text: str | None = None,
        q_emb: list[float] | None = None,
        weights: RankWeights | None = None,
        seed_ids: list[UUID] | None = None,
        as_of: datetime | None = None,
        ef_search: int | None = None,
        top_k: int = 50,
        fuz_threshold: float = 0.3,
        struct_depth: int = 2,
    ) -> list[tuple[UUID, float]]:
        """Compatibility wrapper: return (fact_id, score) tuples only."""
        return [
            (hit.fact_id, hit.score)
            for hit in self.find_hybrid_hits(
                q_text=q_text,
                q_emb=q_emb,
                weights=weights,
                seed_ids=seed_ids,
                as_of=as_of,
                ef_search=ef_search,
                top_k=top_k,
                fuz_threshold=fuz_threshold,
                struct_depth=struct_depth,
            )
        ]
