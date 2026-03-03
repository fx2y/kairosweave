"""World-model repository: snapshot graph + embedding + precedent + outcome persistence (C6)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from kairosweave.infra.db.models import NodeEmbedRecord, WorldEdgeRecord, WorldSnapshotRecord
from sqlalchemy import select, text
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class SnapshotRow:
    id: UUID
    as_of: datetime | None
    graph_hash: str
    node_count: int
    edge_count: int
    config_hash: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SimilarRow:
    node_type: str
    node_id: UUID
    score: float


@dataclass(frozen=True, slots=True)
class PrecedentRow:
    trace_id: UUID
    as_of: datetime
    ord: int
    snapshot_id: UUID
    node_type: str
    node_id: UUID
    score: float
    details: dict[str, Any]


@dataclass(frozen=True, slots=True)
class OutcomeRow:
    id: UUID
    trace_id: UUID
    metric: str
    value: float
    observed_at: datetime
    linked_fact_id: UUID | None
    meta: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ScoreboardRow:
    snapshot_id: UUID
    evaluated_at: datetime
    case_count: int
    hit_at_10: float
    avg_lift: float
    payload: dict[str, Any]


class WorldModelRepository:
    """Persistence seam for C6 world-model workflows (D15-compliant)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _as_of_iso(as_of: datetime | None) -> str | None:
        return as_of.isoformat() if as_of is not None else None

    # ------------------------------------------------------------------
    # Snapshot + edge graph
    # ------------------------------------------------------------------

    def create_snapshot(
        self,
        *,
        as_of: datetime | None,
        graph_hash: str,
        node_count: int,
        edge_count: int,
        config_hash: str,
    ) -> tuple[SnapshotRow, bool]:
        row = self._session.execute(
            text(
                """
                WITH ins AS (
                    INSERT INTO world_snapshot(
                        as_of,
                        graph_hash,
                        node_count,
                        edge_count,
                        config_hash
                    )
                    VALUES (
                        CAST(:as_of AS timestamptz),
                        :graph_hash,
                        :node_count,
                        :edge_count,
                        :config_hash
                    )
                    ON CONFLICT (graph_hash) DO NOTHING
                    RETURNING id, TRUE AS created
                )
                SELECT id, created FROM ins
                UNION ALL
                SELECT ws.id, FALSE AS created
                FROM world_snapshot ws
                WHERE ws.graph_hash = :graph_hash
                  AND NOT EXISTS (SELECT 1 FROM ins)
                LIMIT 1
                """
            ),
            {
                "as_of": self._as_of_iso(as_of),
                "graph_hash": graph_hash,
                "node_count": node_count,
                "edge_count": edge_count,
                "config_hash": config_hash,
            },
        ).one()
        snapshot = self._session.get(WorldSnapshotRecord, row[0])
        assert snapshot is not None
        return self._to_snapshot(snapshot), bool(row[1])

    def get_snapshot(self, snapshot_id: UUID) -> SnapshotRow | None:
        record = self._session.get(WorldSnapshotRecord, snapshot_id)
        if record is None:
            return None
        return self._to_snapshot(record)

    def latest_snapshot(self) -> SnapshotRow | None:
        record = self._session.scalars(
            select(WorldSnapshotRecord).order_by(WorldSnapshotRecord.created_at.desc())
        ).first()
        if record is None:
            return None
        return self._to_snapshot(record)

    def latest_snapshot_as_of(self, as_of: datetime) -> SnapshotRow | None:
        record = self._session.scalars(
            select(WorldSnapshotRecord)
            .where(
                WorldSnapshotRecord.as_of.is_not(None),
                WorldSnapshotRecord.as_of <= as_of,
            )
            .order_by(WorldSnapshotRecord.as_of.desc(), WorldSnapshotRecord.created_at.desc())
        ).first()
        if record is not None:
            return self._to_snapshot(record)
        return self.latest_snapshot()

    def insert_edges(
        self,
        *,
        snapshot_id: UUID,
        edges: list[tuple[str, UUID, str, UUID, float]],
    ) -> None:
        for src_type, src_id, dst_type, dst_id, weight in edges:
            self._session.execute(
                text(
                    """
                    INSERT INTO world_edge(snapshot_id, src_type, src_id, dst_type, dst_id, weight)
                    VALUES (:sid, :src_type, :src_id, :dst_type, :dst_id, :weight)
                    ON CONFLICT (snapshot_id, src_type, src_id, dst_type, dst_id) DO NOTHING
                    """
                ),
                {
                    "sid": str(snapshot_id),
                    "src_type": src_type,
                    "src_id": str(src_id),
                    "dst_type": dst_type,
                    "dst_id": str(dst_id),
                    "weight": float(weight),
                },
            )

    def list_edges(self, *, snapshot_id: UUID) -> list[WorldEdgeRecord]:
        return list(
            self._session.scalars(
                select(WorldEdgeRecord)
                .where(WorldEdgeRecord.snapshot_id == snapshot_id)
                .order_by(
                    WorldEdgeRecord.src_type,
                    WorldEdgeRecord.src_id,
                    WorldEdgeRecord.dst_type,
                    WorldEdgeRecord.dst_id,
                )
            ).all()
        )

    def list_trace_event_rows(
        self,
        *,
        as_of: datetime | None,
    ) -> list[tuple[UUID, int, str, dict[str, Any], datetime]]:
        as_of_sql = "WHERE e.ts <= CAST(:as_of AS timestamptz)" if as_of else ""
        params: dict[str, Any] = {}
        if as_of:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(
            text(
                f"""
                SELECT e.trace_id, e.seq, e.kind, e.payload, e.ts
                FROM trace_event e
                {as_of_sql}
                ORDER BY e.trace_id, e.seq
                """
            ),
            params,
        ).fetchall()
        return [(UUID(str(r[0])), int(r[1]), str(r[2]), dict(r[3] or {}), r[4]) for r in rows]

    def list_fact_rel_rows(
        self,
        *,
        as_of: datetime | None,
    ) -> list[tuple[UUID, UUID, float]]:
        as_of_join = ""
        params: dict[str, Any] = {}
        if as_of:
            params["as_of"] = self._as_of_iso(as_of)
            as_of_join = (
                " AND fs.valid_range @> CAST(:as_of AS timestamptz)"
                " AND fd.valid_range @> CAST(:as_of AS timestamptz)"
            )
        rows = self._session.execute(
            text(
                f"""
                SELECT r.src, r.dst, r.weight
                FROM fact_rel r
                JOIN fact fs ON fs.id = r.src
                JOIN fact fd ON fd.id = r.dst
                WHERE 1=1{as_of_join}
                ORDER BY r.src, r.dst
                """
            ),
            params,
        ).fetchall()
        return [(UUID(str(r[0])), UUID(str(r[1])), float(r[2])) for r in rows]

    def list_fact_entity_rows(
        self,
        *,
        as_of: datetime | None,
    ) -> list[tuple[UUID, UUID]]:
        as_of_sql = "WHERE f.valid_range @> CAST(:as_of AS timestamptz)" if as_of else ""
        params: dict[str, Any] = {}
        if as_of:
            params["as_of"] = self._as_of_iso(as_of)
        rows = self._session.execute(
            text(
                f"""
                SELECT f.id, eid
                FROM fact f
                CROSS JOIN LATERAL unnest(f.entity_ids) AS eid
                {as_of_sql}
                ORDER BY f.id, eid
                """
            ),
            params,
        ).fetchall()
        return [(UUID(str(r[0])), UUID(str(r[1]))) for r in rows]

    # ------------------------------------------------------------------
    # Embeddings + ANN
    # ------------------------------------------------------------------

    def upsert_embeddings(
        self,
        *,
        snapshot_id: UUID,
        config_hash: str,
        vectors: dict[tuple[str, UUID], list[float]],
    ) -> None:
        for (node_type, node_id), emb in vectors.items():
            emb_str = "[" + ",".join(f"{float(v):.8f}" for v in emb) + "]"
            self._session.execute(
                text(
                    """
                    INSERT INTO node_embed(node_type, node_id, snapshot_id, emb, config_hash)
                    VALUES (:node_type, :node_id, :snapshot_id, CAST(:emb AS vector), :config_hash)
                    ON CONFLICT (node_type, node_id, snapshot_id) DO UPDATE
                      SET emb = EXCLUDED.emb,
                          config_hash = EXCLUDED.config_hash,
                          updated_at = now()
                    """
                ),
                {
                    "node_type": node_type,
                    "node_id": str(node_id),
                    "snapshot_id": str(snapshot_id),
                    "emb": emb_str,
                    "config_hash": config_hash,
                },
            )

    def get_embedding(
        self,
        *,
        snapshot_id: UUID,
        node_type: str,
        node_id: UUID,
    ) -> list[float] | None:
        row = self._session.get(NodeEmbedRecord, (node_type, node_id, snapshot_id))
        if row is None:
            return None
        return [float(v) for v in row.emb]

    def find_structural_similar(
        self,
        *,
        snapshot_id: UUID,
        node_type: str,
        node_id: UUID,
        emb: list[float],
        k: int,
    ) -> list[SimilarRow]:
        emb_str = "[" + ",".join(f"{float(v):.8f}" for v in emb) + "]"
        rows = self._session.execute(
            text(
                """
                SELECT ne.node_type, ne.node_id, 1.0 - (ne.emb <-> CAST(:emb AS vector)) AS score
                FROM node_embed ne
                WHERE ne.snapshot_id = :sid
                  AND NOT (ne.node_type = :node_type AND ne.node_id = :node_id)
                ORDER BY ne.emb <-> CAST(:emb AS vector), ne.node_type ASC, ne.node_id ASC
                LIMIT :k
                """
            ),
            {
                "emb": emb_str,
                "sid": str(snapshot_id),
                "node_type": node_type,
                "node_id": str(node_id),
                "k": int(k),
            },
        ).fetchall()
        return [
            SimilarRow(node_type=str(r[0]), node_id=UUID(str(r[1])), score=float(r[2]))
            for r in rows
        ]

    def explain_structural_similar(
        self,
        *,
        snapshot_id: UUID,
        node_type: str,
        node_id: UUID,
        emb: list[float],
        k: int,
    ) -> str:
        emb_str = "[" + ",".join(f"{float(v):.8f}" for v in emb) + "]"
        rows = self._session.execute(
            text(
                """
                EXPLAIN (ANALYZE, BUFFERS)
                SELECT ne.node_type, ne.node_id
                FROM node_embed ne
                WHERE ne.snapshot_id = :sid
                  AND NOT (ne.node_type = :node_type AND ne.node_id = :node_id)
                ORDER BY ne.emb <-> CAST(:emb AS vector), ne.node_type ASC, ne.node_id ASC
                LIMIT :k
                """
            ),
            {
                "emb": emb_str,
                "sid": str(snapshot_id),
                "node_type": node_type,
                "node_id": str(node_id),
                "k": int(k),
            },
        ).fetchall()
        return "\n".join(str(r[0]) for r in rows)

    # ------------------------------------------------------------------
    # Similarity context helpers
    # ------------------------------------------------------------------

    def get_trace_policy(self, trace_id: UUID) -> str | None:
        row = self._session.execute(
            text("SELECT policy_id FROM trace WHERE id = :tid"),
            {"tid": str(trace_id)},
        ).fetchone()
        if row is None:
            return None
        return str(row[0])

    def get_trace_policies(self, trace_ids: list[UUID]) -> dict[UUID, str]:
        if not trace_ids:
            return {}
        ids_arr = "ARRAY[" + ",".join(f"'{trace_id}'::uuid" for trace_id in trace_ids) + "]::uuid[]"
        rows = self._session.execute(
            text(
                f"""
                SELECT id, policy_id
                FROM trace
                WHERE id = ANY({ids_arr})
                """
            )
        ).fetchall()
        return {UUID(str(r[0])): str(r[1]) for r in rows}

    def trace_exists(self, trace_id: UUID) -> bool:
        row = self._session.execute(
            text("SELECT 1 FROM trace WHERE id = :tid LIMIT 1"),
            {"tid": str(trace_id)},
        ).fetchone()
        return row is not None

    # ------------------------------------------------------------------
    # Persisted precedents
    # ------------------------------------------------------------------

    def list_precedents(self, *, trace_id: UUID, as_of: datetime) -> list[PrecedentRow]:
        rows = self._session.execute(
            text(
                """
                SELECT trace_id, as_of, ord, snapshot_id, node_type, node_id, score, details
                FROM trace_precedent
                WHERE trace_id = :trace_id AND as_of = CAST(:as_of AS timestamptz)
                ORDER BY ord ASC
                """
            ),
            {
                "trace_id": str(trace_id),
                "as_of": self._as_of_iso(as_of),
            },
        ).fetchall()
        return [
            PrecedentRow(
                trace_id=UUID(str(r[0])),
                as_of=r[1],
                ord=int(r[2]),
                snapshot_id=UUID(str(r[3])),
                node_type=str(r[4]),
                node_id=UUID(str(r[5])),
                score=float(r[6]),
                details=dict(r[7] or {}),
            )
            for r in rows
        ]

    def insert_precedents(
        self,
        *,
        trace_id: UUID,
        as_of: datetime,
        snapshot_id: UUID,
        rows: list[tuple[int, str, UUID, float, dict[str, Any]]],
    ) -> list[PrecedentRow]:
        for ord_, node_type, node_id, score, details in rows:
            self._session.execute(
                text(
                    """
                    INSERT INTO trace_precedent(
                        trace_id,
                        as_of,
                        ord,
                        snapshot_id,
                        node_type,
                        node_id,
                        score,
                        details
                    )
                    VALUES (
                        :trace_id,
                        CAST(:as_of AS timestamptz),
                        :ord,
                        :snapshot_id,
                        :node_type,
                        :node_id,
                        :score,
                        CAST(:details AS jsonb)
                    )
                    ON CONFLICT (trace_id, as_of, ord) DO NOTHING
                    """
                ),
                {
                    "trace_id": str(trace_id),
                    "as_of": self._as_of_iso(as_of),
                    "ord": int(ord_),
                    "snapshot_id": str(snapshot_id),
                    "node_type": node_type,
                    "node_id": str(node_id),
                    "score": float(score),
                    "details": json.dumps(details, sort_keys=True),
                },
            )
        return self.list_precedents(trace_id=trace_id, as_of=as_of)

    def list_precedent_cases(self, *, snapshot_id: UUID) -> list[tuple[UUID, datetime]]:
        rows = self._session.execute(
            text(
                """
                SELECT DISTINCT trace_id, as_of
                FROM trace_precedent
                WHERE snapshot_id = :snapshot_id
                ORDER BY trace_id, as_of
                """
            ),
            {"snapshot_id": str(snapshot_id)},
        ).fetchall()
        return [(UUID(str(r[0])), r[1]) for r in rows]

    # ------------------------------------------------------------------
    # Outcome edges + scoreboard
    # ------------------------------------------------------------------

    def insert_outcome(
        self,
        *,
        trace_id: UUID,
        metric: str,
        value: float,
        observed_at: datetime,
        linked_fact_id: UUID | None,
        meta: dict[str, Any],
    ) -> OutcomeRow:
        row = self._session.execute(
            text(
                """
                INSERT INTO trace_outcome(
                    trace_id,
                    metric,
                    value,
                    observed_at,
                    linked_fact_id,
                    meta
                )
                VALUES (
                    :trace_id,
                    :metric,
                    :value,
                    CAST(:observed_at AS timestamptz),
                    :linked_fact_id,
                    CAST(:meta AS jsonb)
                )
                RETURNING id
                """
            ),
            {
                "trace_id": str(trace_id),
                "metric": metric,
                "value": float(value),
                "observed_at": self._as_of_iso(observed_at),
                "linked_fact_id": str(linked_fact_id) if linked_fact_id is not None else None,
                "meta": json.dumps(meta, sort_keys=True),
            },
        ).one()
        out = self._session.execute(
            text(
                """
                SELECT id, trace_id, metric, value, observed_at, linked_fact_id, meta
                FROM trace_outcome
                WHERE id = :id
                """
            ),
            {"id": str(row[0])},
        ).one()
        return OutcomeRow(
            id=UUID(str(out[0])),
            trace_id=UUID(str(out[1])),
            metric=str(out[2]),
            value=float(out[3]),
            observed_at=out[4],
            linked_fact_id=UUID(str(out[5])) if out[5] is not None else None,
            meta=dict(out[6] or {}),
        )

    def list_outcomes(
        self,
        *,
        trace_id: UUID | None = None,
        metric: str | None = None,
    ) -> list[OutcomeRow]:
        where: list[str] = []
        params: dict[str, Any] = {}
        if trace_id is not None:
            where.append("trace_id = :trace_id")
            params["trace_id"] = str(trace_id)
        if metric is not None:
            where.append("metric = :metric")
            params["metric"] = metric
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""

        rows = self._session.execute(
            text(
                f"""
                SELECT id, trace_id, metric, value, observed_at, linked_fact_id, meta
                FROM trace_outcome
                {where_sql}
                ORDER BY observed_at ASC, id ASC
                """
            ),
            params,
        ).fetchall()
        return [
            OutcomeRow(
                id=UUID(str(r[0])),
                trace_id=UUID(str(r[1])),
                metric=str(r[2]),
                value=float(r[3]),
                observed_at=r[4],
                linked_fact_id=UUID(str(r[5])) if r[5] is not None else None,
                meta=dict(r[6] or {}),
            )
            for r in rows
        ]

    def mean_outcome_value(self, *, trace_ids: list[UUID], metric: str) -> float | None:
        if not trace_ids:
            return None
        ids_arr = "ARRAY[" + ",".join(f"'{trace_id}'::uuid" for trace_id in trace_ids) + "]::uuid[]"
        row = self._session.execute(
            text(
                f"""
                SELECT AVG(value)
                FROM trace_outcome
                WHERE trace_id = ANY({ids_arr})
                  AND metric = :metric
                """
            ),
            {"metric": metric},
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return float(row[0])

    def upsert_scoreboard(
        self,
        *,
        snapshot_id: UUID,
        case_count: int,
        hit_at_10: float,
        avg_lift: float,
        payload: dict[str, Any],
    ) -> ScoreboardRow:
        self._session.execute(
            text(
                """
                INSERT INTO world_eval_scoreboard(
                    snapshot_id,
                    case_count,
                    hit_at_10,
                    avg_lift,
                    payload
                )
                VALUES (
                    :snapshot_id,
                    :case_count,
                    :hit_at_10,
                    :avg_lift,
                    CAST(:payload AS jsonb)
                )
                ON CONFLICT (snapshot_id) DO UPDATE
                  SET case_count = EXCLUDED.case_count,
                      hit_at_10 = EXCLUDED.hit_at_10,
                      avg_lift = EXCLUDED.avg_lift,
                      payload = EXCLUDED.payload,
                      evaluated_at = now()
                """
            ),
            {
                "snapshot_id": str(snapshot_id),
                "case_count": int(case_count),
                "hit_at_10": float(hit_at_10),
                "avg_lift": float(avg_lift),
                "payload": json.dumps(payload, sort_keys=True),
            },
        )
        row = self._session.execute(
            text(
                """
                SELECT snapshot_id, evaluated_at, case_count, hit_at_10, avg_lift, payload
                FROM world_eval_scoreboard
                WHERE snapshot_id = :snapshot_id
                """
            ),
            {"snapshot_id": str(snapshot_id)},
        ).one()
        return ScoreboardRow(
            snapshot_id=UUID(str(row[0])),
            evaluated_at=row[1],
            case_count=int(row[2]),
            hit_at_10=float(row[3]),
            avg_lift=float(row[4]),
            payload=dict(row[5] or {}),
        )

    def get_scoreboard(self, *, snapshot_id: UUID | None = None) -> ScoreboardRow | None:
        if snapshot_id is not None:
            row = self._session.execute(
                text(
                    """
                    SELECT snapshot_id, evaluated_at, case_count, hit_at_10, avg_lift, payload
                    FROM world_eval_scoreboard
                    WHERE snapshot_id = :snapshot_id
                    """
                ),
                {"snapshot_id": str(snapshot_id)},
            ).fetchone()
        else:
            row = self._session.execute(
                text(
                    """
                    SELECT snapshot_id, evaluated_at, case_count, hit_at_10, avg_lift, payload
                    FROM world_eval_scoreboard
                    ORDER BY evaluated_at DESC
                    LIMIT 1
                    """
                )
            ).fetchone()

        if row is None:
            return None
        return ScoreboardRow(
            snapshot_id=UUID(str(row[0])),
            evaluated_at=row[1],
            case_count=int(row[2]),
            hit_at_10=float(row[3]),
            avg_lift=float(row[4]),
            payload=dict(row[5] or {}),
        )

    @staticmethod
    def _to_snapshot(row: WorldSnapshotRecord) -> SnapshotRow:
        return SnapshotRow(
            id=row.id,
            as_of=row.as_of,
            graph_hash=row.graph_hash,
            node_count=row.node_count,
            edge_count=row.edge_count,
            config_hash=row.config_hash,
            created_at=row.created_at,
        )
