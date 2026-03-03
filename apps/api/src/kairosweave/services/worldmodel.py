"""World-model application service (C6)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from kairosweave.domain.sanitize import sanitize_json
from kairosweave.infra.db.repositories.events import EventRepository
from kairosweave.infra.db.repositories.fact import FactRepository
from kairosweave.infra.db.repositories.worldmodel import (
    OutcomeRow,
    PrecedentRow,
    ScoreboardRow,
    SnapshotRow,
    WorldModelRepository,
)
from kairosweave.services.emit import emit
from kairosweave.worldmodel.domain import (
    DEFAULT_SIMILARITY_WEIGHTS,
    EmbeddingConfig,
    blend_similarity,
    embedding_hash,
    graph_hash,
    normalize_as_of,
    step_node_id,
    train_structural_embeddings,
)


class WorldModelService:
    """Pure orchestration service for C6 world-model primitives (no direct SQL in routes)."""

    def __init__(
        self,
        *,
        world_repo: WorldModelRepository,
        fact_repo: FactRepository,
        event_repo: EventRepository,
    ) -> None:
        self._world = world_repo
        self._facts = fact_repo
        self._events = event_repo

    # ------------------------------------------------------------------
    # Snapshot / embedding
    # ------------------------------------------------------------------

    def build_snapshot(self, *, as_of: datetime | None) -> dict[str, Any]:
        as_of_utc = normalize_as_of(as_of)
        trace_rows = self._world.list_trace_event_rows(as_of=as_of_utc)
        fact_rel_rows = self._world.list_fact_rel_rows(as_of=as_of_utc)
        fact_entity_rows = self._world.list_fact_entity_rows(as_of=as_of_utc)

        edge_map: dict[tuple[str, UUID, str, UUID], float] = {}

        def upsert_edge(src_t: str, src_id: UUID, dst_t: str, dst_id: UUID, weight: float) -> None:
            key = (src_t, src_id, dst_t, dst_id)
            prev = edge_map.get(key)
            if prev is None or weight > prev:
                edge_map[key] = weight

        prev_step_by_trace: dict[UUID, UUID] = {}
        for trace_id, seq, _kind, payload, _ts in trace_rows:
            step_id = step_node_id(trace_id, seq)
            upsert_edge("trace", trace_id, "step", step_id, 1.0)

            prev = prev_step_by_trace.get(trace_id)
            if prev is not None:
                upsert_edge("step", prev, "step", step_id, 1.0)
            prev_step_by_trace[trace_id] = step_id

            for fact_id in _payload_uuid_list(payload, "fact_id", "fact_ids", "facts"):
                upsert_edge("step", step_id, "fact", fact_id, 1.0)
            for entity_id in _payload_uuid_list(
                payload,
                "entity_id",
                "entity_ids",
                "actor_entity_id",
                "target_entity_id",
            ):
                upsert_edge("step", step_id, "entity", entity_id, 1.0)

        for src, dst, weight in fact_rel_rows:
            upsert_edge("fact", src, "fact", dst, weight)

        for fact_id, entity_id in fact_entity_rows:
            upsert_edge("fact", fact_id, "entity", entity_id, 1.0)

        canonical_edges = [
            (src_t, src_id, dst_t, dst_id, edge_map[(src_t, src_id, dst_t, dst_id)])
            for (src_t, src_id, dst_t, dst_id) in sorted(
                edge_map,
                key=lambda item: (item[0], str(item[1]), item[2], str(item[3])),
            )
        ]

        ghash = graph_hash(canonical_edges, as_of=as_of_utc)
        node_ids = {(src_t, src_id) for src_t, src_id, _dst_t, _dst_id, _w in canonical_edges} | {
            (_dst_t, _dst_id) for _src_t, _src_id, _dst_t, _dst_id, _w in canonical_edges
        }

        graph_cfg = {
            "version": "wm-graph-v1",
            "trace_rows": len(trace_rows),
            "fact_rel_rows": len(fact_rel_rows),
            "fact_entity_rows": len(fact_entity_rows),
        }
        cfg_hash = hashlib.sha256(
            json.dumps(graph_cfg, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()

        snapshot, created = self._world.create_snapshot(
            as_of=as_of_utc,
            graph_hash=ghash,
            node_count=len(node_ids),
            edge_count=len(canonical_edges),
            config_hash=cfg_hash,
        )
        if created:
            self._world.insert_edges(snapshot_id=snapshot.id, edges=canonical_edges)

        return {
            "snapshot_id": snapshot.id,
            "as_of": as_of_utc,
            "graph_hash": ghash,
            "node_count": len(node_ids),
            "edge_count": len(canonical_edges),
            "created": created,
        }

    def train_embeddings(
        self,
        *,
        snapshot_id: UUID,
        cfg: EmbeddingConfig | None = None,
    ) -> dict[str, Any]:
        snapshot = self._world.get_snapshot(snapshot_id)
        if snapshot is None:
            raise KeyError(f"snapshot {snapshot_id} not found")

        cfg_eff = cfg or EmbeddingConfig()
        edges = [
            (row.src_type, row.src_id, row.dst_type, row.dst_id, float(row.weight))
            for row in self._world.list_edges(snapshot_id=snapshot_id)
        ]
        vectors = train_structural_embeddings(edges, cfg=cfg_eff)
        self._world.upsert_embeddings(
            snapshot_id=snapshot_id,
            config_hash=cfg_eff.config_hash(),
            vectors=vectors,
        )
        return {
            "snapshot_id": snapshot_id,
            "vector_count": len(vectors),
            "config": cfg_eff.as_dict(),
            "config_hash": cfg_eff.config_hash(),
            "embedding_hash": embedding_hash(vectors),
        }

    # ------------------------------------------------------------------
    # Similarity / precedent / outcome / simulate / eval
    # ------------------------------------------------------------------

    def similar(
        self,
        *,
        node_type: str,
        node_id: UUID,
        snapshot_id: UUID | None,
        k: int,
        as_of: datetime | None,
        debug: bool = False,
    ) -> tuple[list[dict[str, Any]], SnapshotRow, str]:
        as_of_utc = normalize_as_of(as_of)
        snapshot = self._resolve_snapshot(snapshot_id, as_of_utc)
        emb = self._world.get_embedding(
            snapshot_id=snapshot.id,
            node_type=node_type,
            node_id=node_id,
        )
        if emb is None:
            raise KeyError(f"embedding missing for {node_type}:{node_id} in snapshot {snapshot.id}")

        struct_rows = self._world.find_structural_similar(
            snapshot_id=snapshot.id,
            node_type=node_type,
            node_id=node_id,
            emb=emb,
            k=max(k * 4, 40),
        )
        struct_scores = {(row.node_type, row.node_id): float(row.score) for row in struct_rows}

        sem_scores: dict[tuple[str, UUID], float] = {}
        time_scores: dict[tuple[str, UUID], float] = {}
        policy_scores: dict[tuple[str, UUID], float] = {}

        if node_type == "fact":
            fact = self._facts.get_by_id(node_id)
            if fact is not None:
                hits = self._facts.find_hybrid_hits(
                    q_text=fact.assertion,
                    q_emb=fact.emb,
                    seed_ids=[node_id],
                    as_of=as_of_utc,
                    top_k=max(k * 4, 40),
                )
                for hit in hits:
                    nid = ("fact", hit.fact_id)
                    sem_scores[nid] = hit.channels.sem
                    time_scores[nid] = hit.channels.time

        if node_type == "trace":
            query_policy = self._world.get_trace_policy(node_id)
            trace_ids = [row.node_id for row in struct_rows if row.node_type == "trace"]
            policies = self._world.get_trace_policies(trace_ids)
            if query_policy is not None:
                for trace_candidate in trace_ids:
                    policy_scores[("trace", trace_candidate)] = (
                        1.0 if policies.get(trace_candidate) == query_policy else 0.0
                    )

        blended = blend_similarity(
            struct_scores=struct_scores,
            sem_scores=sem_scores,
            time_scores=time_scores,
            policy_scores=policy_scores,
            weights=DEFAULT_SIMILARITY_WEIGHTS,
        )

        ranked = sorted(
            blended.items(),
            key=lambda item: (-item[1], item[0][0], str(item[0][1])),
        )[:k]
        items = [
            {
                "node_type": nid[0],
                "node_id": nid[1],
                "score": score,
                "channels": {
                    "struct": struct_scores.get(nid, 0.0),
                    "sem": sem_scores.get(nid, 0.0),
                    "time": time_scores.get(nid, 0.0),
                    "policy": policy_scores.get(nid, 0.0),
                },
                "weights": {
                    "version": DEFAULT_SIMILARITY_WEIGHTS.version,
                    "w_struct": DEFAULT_SIMILARITY_WEIGHTS.w_struct,
                    "w_sem": DEFAULT_SIMILARITY_WEIGHTS.w_sem,
                    "w_time": DEFAULT_SIMILARITY_WEIGHTS.w_time,
                    "w_policy": DEFAULT_SIMILARITY_WEIGHTS.w_policy,
                },
            }
            for nid, score in ranked
        ]

        explain = "disabled"
        if debug:
            explain = self._world.explain_structural_similar(
                snapshot_id=snapshot.id,
                node_type=node_type,
                node_id=node_id,
                emb=emb,
                k=max(k, 1),
            )
        return items, snapshot, explain

    def persist_precedents(
        self,
        *,
        trace_id: UUID,
        as_of: datetime | None,
        snapshot_id: UUID | None,
        k: int,
    ) -> tuple[list[PrecedentRow], SnapshotRow]:
        if not self._world.trace_exists(trace_id):
            raise KeyError(f"trace {trace_id} not found")

        as_of_utc = normalize_as_of(as_of)
        snapshot = self._resolve_snapshot(snapshot_id, as_of_utc)
        as_of_utc = as_of_utc or snapshot.as_of or datetime.now(tz=UTC)

        existing = self._world.list_precedents(trace_id=trace_id, as_of=as_of_utc)
        if existing:
            return existing, snapshot

        similar, _snapshot, _explain = self.similar(
            node_type="trace",
            node_id=trace_id,
            snapshot_id=snapshot.id,
            k=max(k * 4, 20),
            as_of=as_of_utc,
        )
        ranked_trace_hits = [
            hit for hit in similar if hit["node_type"] == "trace" and hit["node_id"] != trace_id
        ][:k]

        rows = [
            (
                i + 1,
                str(hit["node_type"]),
                hit["node_id"],
                float(hit["score"]),
                {
                    "channels": hit["channels"],
                    "weights": hit["weights"],
                },
            )
            for i, hit in enumerate(ranked_trace_hits)
        ]

        stored = self._world.insert_precedents(
            trace_id=trace_id,
            as_of=as_of_utc,
            snapshot_id=snapshot.id,
            rows=rows,
        )

        emit(
            "precedent.selected",
            {
                "trace_id": str(trace_id),
                "as_of": as_of_utc.isoformat(),
                "snapshot_id": str(snapshot.id),
                "precedent_ids": [str(p.node_id) for p in stored],
            },
            [str(trace_id), *[str(p.node_id) for p in stored]],
            self._events,
        )
        return stored, snapshot

    def record_outcome(
        self,
        *,
        trace_id: UUID,
        metric: str,
        value: float,
        observed_at: datetime,
        linked_fact_id: UUID | None,
        meta: dict[str, Any],
    ) -> OutcomeRow:
        if not self._world.trace_exists(trace_id):
            raise KeyError(f"trace {trace_id} not found")

        clean_metric = str(sanitize_json(metric)).strip()
        if not clean_metric:
            raise ValueError("metric must contain non-whitespace characters")
        clean_meta = sanitize_json(meta)
        if not isinstance(clean_meta, dict):
            clean_meta = {}

        outcome = self._world.insert_outcome(
            trace_id=trace_id,
            metric=clean_metric,
            value=float(value),
            observed_at=normalize_as_of(observed_at) or datetime.now(tz=UTC),
            linked_fact_id=linked_fact_id,
            meta=clean_meta,
        )

        emit(
            "outcome.observed",
            {
                "outcome_id": str(outcome.id),
                "trace_id": str(outcome.trace_id),
                "metric": outcome.metric,
                "value": outcome.value,
                "observed_at": outcome.observed_at.isoformat(),
                "linked_fact_id": str(outcome.linked_fact_id) if outcome.linked_fact_id else None,
                "meta": outcome.meta,
            },
            [str(trace_id)],
            self._events,
        )
        return outcome

    def simulate(
        self,
        *,
        trace_id: UUID,
        metric: str,
        as_of: datetime | None,
        snapshot_id: UUID | None,
        k: int,
    ) -> dict[str, Any]:
        precedents, snapshot = self.persist_precedents(
            trace_id=trace_id,
            as_of=as_of,
            snapshot_id=snapshot_id,
            k=k,
        )

        precedent_trace_ids = [p.node_id for p in precedents if p.node_type == "trace"]
        baseline = self._world.mean_outcome_value(trace_ids=precedent_trace_ids, metric=metric)

        delta = baseline if baseline is not None else 0.0
        confidence = min(1.0, len(precedent_trace_ids) / max(float(k), 1.0))
        assumptions = [
            f"metric={metric}",
            f"snapshot_id={snapshot.id}",
            "heuristic=mean_precedent_outcome",
        ]

        emit(
            "simulate.completed",
            {
                "trace_id": str(trace_id),
                "snapshot_id": str(snapshot.id),
                "metric": metric,
                "precedents": [str(pid) for pid in precedent_trace_ids],
                "delta": delta,
                "confidence": confidence,
                "assumptions": assumptions,
            },
            [str(trace_id), *[str(pid) for pid in precedent_trace_ids]],
            self._events,
        )

        return {
            "trace_id": trace_id,
            "snapshot_id": snapshot.id,
            "metric": metric,
            "delta": delta,
            "confidence": confidence,
            "based_on": precedent_trace_ids,
            "assumptions": assumptions,
        }

    def run_eval(self, *, snapshot_id: UUID | None) -> tuple[ScoreboardRow, SnapshotRow]:
        snapshot = self._resolve_snapshot(snapshot_id, None)

        cases = self._world.list_precedent_cases(snapshot_id=snapshot.id)
        hits = 0
        lifts: list[float] = []
        case_rows: list[dict[str, Any]] = []

        for trace_id, as_of in cases:
            chosen = self._world.list_precedents(trace_id=trace_id, as_of=as_of)
            chosen_top3 = [row.node_id for row in chosen if row.node_type == "trace"][:3]
            recomputed, _snap, _explain = self.similar(
                node_type="trace",
                node_id=trace_id,
                snapshot_id=snapshot.id,
                k=10,
                as_of=as_of,
            )
            recomputed_top10 = [
                item["node_id"] for item in recomputed if item["node_type"] == "trace"
            ][:10]
            hit = int(any(trace_candidate in recomputed_top10 for trace_candidate in chosen_top3))
            hits += hit

            outcomes = self._world.list_outcomes(trace_id=trace_id)
            trace_lifts: list[float] = []
            chosen_trace_ids = [row.node_id for row in chosen if row.node_type == "trace"]
            for outcome in outcomes:
                baseline = self._world.mean_outcome_value(
                    trace_ids=chosen_trace_ids,
                    metric=outcome.metric,
                )
                if baseline is None:
                    continue
                delta = outcome.value - baseline
                lifts.append(delta)
                trace_lifts.append(delta)

            case_rows.append(
                {
                    "trace_id": str(trace_id),
                    "as_of": as_of.isoformat(),
                    "chosen": [str(tid) for tid in chosen_top3],
                    "recomputed": [str(tid) for tid in recomputed_top10],
                    "hit_at_10": hit,
                    "lift_samples": len(trace_lifts),
                }
            )

        case_count = len(cases)
        hit_at_10 = (hits / case_count) if case_count else 0.0
        avg_lift = (sum(lifts) / len(lifts)) if lifts else 0.0

        scoreboard = self._world.upsert_scoreboard(
            snapshot_id=snapshot.id,
            case_count=case_count,
            hit_at_10=hit_at_10,
            avg_lift=avg_lift,
            payload={
                "cases": case_rows,
                "lift_count": len(lifts),
            },
        )

        emit(
            "eval.completed",
            {
                "snapshot_id": str(snapshot.id),
                "case_count": case_count,
                "hit_at_10": hit_at_10,
                "avg_lift": avg_lift,
            },
            [str(snapshot.id)],
            self._events,
        )
        return scoreboard, snapshot

    def get_scoreboard(self, *, snapshot_id: UUID | None) -> ScoreboardRow | None:
        return self._world.get_scoreboard(snapshot_id=snapshot_id)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_snapshot(
        self,
        snapshot_id: UUID | None,
        as_of: datetime | None,
    ) -> SnapshotRow:
        if snapshot_id is not None:
            snapshot = self._world.get_snapshot(snapshot_id)
        elif as_of is not None:
            snapshot = self._world.latest_snapshot_as_of(as_of)
        else:
            snapshot = self._world.latest_snapshot()
        if snapshot is None:
            raise KeyError("snapshot not found")
        return snapshot


def _payload_uuid_list(payload: dict[str, Any], *keys: str) -> list[UUID]:
    out: list[UUID] = []
    seen: set[UUID] = set()

    def _try_push(value: Any) -> None:
        if isinstance(value, UUID):
            if value not in seen:
                seen.add(value)
                out.append(value)
            return
        if isinstance(value, str):
            try:
                parsed = UUID(value)
            except ValueError:
                return
            if parsed not in seen:
                seen.add(parsed)
                out.append(parsed)
            return
        if isinstance(value, dict):
            for key in ("id", "fact_id", "entity_id"):
                if key in value:
                    _try_push(value[key])
            return
        if isinstance(value, list):
            for item in value:
                _try_push(item)

    for key in keys:
        if key in payload:
            _try_push(payload[key])
    return out
