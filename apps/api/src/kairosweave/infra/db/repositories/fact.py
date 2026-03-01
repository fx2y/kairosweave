"""Fact repository: temporal read/write seams for the fact plane (N221/N222)."""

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
    ) -> FactEvidenceRecord:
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
        return self._session.scalars(
            select(FactEvidenceRecord).where(
                FactEvidenceRecord.fact_id == fact_id,
                FactEvidenceRecord.content_id == content_id,
                FactEvidenceRecord.span == span,
            )
        ).one()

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
