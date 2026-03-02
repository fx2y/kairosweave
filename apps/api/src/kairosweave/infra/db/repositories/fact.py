"""Fact repository: temporal read/write seams for the fact plane (N221/N222/N411/N413/N422)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from kairosweave.infra.db.models import FactEvidenceRecord, FactRecord, FactRelRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session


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

    def get_evidence(self, fact_id: UUID) -> list[FactEvidenceRecord]:
        return list(
            self._session.scalars(
                select(FactEvidenceRecord).where(FactEvidenceRecord.fact_id == fact_id)
            ).all()
        )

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
        self._session.execute(text("SET LOCAL hnsw.ef_search = :ef"), {"ef": ef})

    # ------------------------------------------------------------------
    # N521: Lexical channel – FTS retrieval path
    # ------------------------------------------------------------------

    def find_candidates_lex(
        self,
        q_text: str,
        top_k: int = 50,
    ) -> list[tuple[UUID, float]]:
        """Lexical candidate retrieval via FTS (N521/ST315/TK: pin english config).

        Uses websearch_to_tsquery('english', ...) + ts_rank_cd on generated fts column.
        english config must match to_tsvector config in generated column (TK).
        Returns list of (fact_id, lex_score) ordered by score DESC; capped at top_k.
        """
        rows = self._session.execute(
            text(
                """
                WITH q AS (SELECT websearch_to_tsquery('english', :qtxt) tsq)
                SELECT f.id, ts_rank_cd(f.fts, q.tsq) lex
                FROM fact f, q
                WHERE f.fts @@ q.tsq
                ORDER BY lex DESC
                LIMIT :k
                """
            ),
            {"qtxt": q_text, "k": top_k},
        ).fetchall()
        return [(UUID(str(r[0])), float(r[1])) for r in rows]
