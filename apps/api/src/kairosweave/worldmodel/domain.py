"""World-model pure domain logic: deterministic graph/embedding/similarity primitives (C6).

No DB/IO in this module.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from uuid import NAMESPACE_URL, UUID, uuid5


class WorldNodeType(StrEnum):
    TRACE = "trace"
    STEP = "step"
    FACT = "fact"
    ENTITY = "entity"


@dataclass(frozen=True, slots=True)
class WorldEdge:
    snapshot_id: UUID
    src_type: str
    src_id: UUID
    dst_type: str
    dst_id: UUID
    weight: float


@dataclass(frozen=True, slots=True)
class EmbeddingConfig:
    """Fixed training config for deterministic structural vectors (C6-B)."""

    dim: int = 128
    walk_length: int = 40
    num_walks: int = 20
    p: float = 1.0
    q: float = 0.5
    seed: int = 42
    version: str = "wm-emb-v1"

    def as_dict(self) -> dict[str, object]:
        return {
            "dim": self.dim,
            "walk_length": self.walk_length,
            "num_walks": self.num_walks,
            "p": self.p,
            "q": self.q,
            "seed": self.seed,
            "version": self.version,
        }

    def config_hash(self) -> str:
        blob = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class SimilarityWeights:
    """Versioned C6 similarity blend (struct+sem+time+policy)."""

    w_struct: float
    w_sem: float
    w_time: float
    w_policy: float
    version: str = "wm-sim-v1"


DEFAULT_SIMILARITY_WEIGHTS = SimilarityWeights(
    w_struct=0.55,
    w_sem=0.25,
    w_time=0.10,
    w_policy=0.10,
)


def normalize_as_of(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def step_node_id(trace_id: UUID, seq: int) -> UUID:
    """Stable UUID for step node; same trace_id+seq always resolves identically."""
    return uuid5(NAMESPACE_URL, f"step:{trace_id}:{seq}")


def graph_hash(
    edges: Iterable[tuple[str, UUID, str, UUID, float]],
    *,
    as_of: datetime | None,
) -> str:
    canonical = [
        (src_t, str(src_id), dst_t, str(dst_id), round(weight, 6))
        for src_t, src_id, dst_t, dst_id, weight in edges
    ]
    canonical.sort()
    payload = {
        "as_of": as_of.isoformat() if as_of else None,
        "edges": canonical,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def _norm01(scores: dict[tuple[str, UUID], float]) -> dict[tuple[str, UUID], float]:
    if not scores:
        return {}
    lo, hi = min(scores.values()), max(scores.values())
    if hi == lo:
        return {k: 1.0 for k in scores}
    span = hi - lo
    return {k: (v - lo) / span for k, v in scores.items()}


def blend_similarity(
    *,
    struct_scores: dict[tuple[str, UUID], float],
    sem_scores: dict[tuple[str, UUID], float],
    time_scores: dict[tuple[str, UUID], float],
    policy_scores: dict[tuple[str, UUID], float],
    weights: SimilarityWeights = DEFAULT_SIMILARITY_WEIGHTS,
) -> dict[tuple[str, UUID], float]:
    struct_n = _norm01(struct_scores)
    sem_n = _norm01(sem_scores)
    time_n = _norm01(time_scores)

    all_ids: set[tuple[str, UUID]] = set(struct_scores)
    all_ids.update(sem_scores)
    all_ids.update(time_scores)
    all_ids.update(policy_scores)

    return {
        nid: (
            weights.w_struct * struct_n.get(nid, 0.0)
            + weights.w_sem * sem_n.get(nid, 0.0)
            + weights.w_time * time_n.get(nid, 0.0)
            + weights.w_policy * policy_scores.get(nid, 0.0)
        )
        for nid in all_ids
    }


def _choose_next(
    *,
    rng: random.Random,
    neighbors: list[tuple[str, UUID]],
    prev: tuple[str, UUID] | None,
    prev_neighbors: set[tuple[str, UUID]],
    p: float,
    q: float,
) -> tuple[str, UUID]:
    if not neighbors:
        raise ValueError("neighbors must be non-empty")
    if prev is None:
        return neighbors[rng.randrange(len(neighbors))]

    inv_p = 1.0 / p if p > 0 else 1.0
    inv_q = 1.0 / q if q > 0 else 1.0

    weights: list[float] = []
    for cand in neighbors:
        if cand == prev:
            weights.append(inv_p)
        elif cand in prev_neighbors:
            weights.append(1.0)
        else:
            weights.append(inv_q)

    total = sum(weights)
    pick = rng.random() * total
    acc = 0.0
    for cand, w in zip(neighbors, weights, strict=True):
        acc += w
        if acc >= pick:
            return cand
    return neighbors[-1]


def train_structural_embeddings(
    edges: Iterable[tuple[str, UUID, str, UUID, float]],
    *,
    cfg: EmbeddingConfig,
) -> dict[tuple[str, UUID], list[float]]:
    """Deterministic node2vec-style biased random walks over the snapshot graph (C6-B)."""
    adjacency: dict[tuple[str, UUID], set[tuple[str, UUID]]] = {}
    nodes: set[tuple[str, UUID]] = set()

    for src_t, src_id, dst_t, dst_id, _weight in edges:
        src = (src_t, src_id)
        dst = (dst_t, dst_id)
        nodes.add(src)
        nodes.add(dst)
        adjacency.setdefault(src, set()).add(dst)
        adjacency.setdefault(dst, set()).add(src)

    ordered_nodes = sorted(nodes, key=lambda n: (n[0], str(n[1])))
    ordered_adj = {
        node: sorted(neigh, key=lambda n: (n[0], str(n[1]))) for node, neigh in adjacency.items()
    }

    vectors: dict[tuple[str, UUID], list[float]] = {
        node: [0.0 for _ in range(cfg.dim)] for node in ordered_nodes
    }

    for node in ordered_nodes:
        seed_bytes = hashlib.sha256(f"{node[0]}:{node[1]}:{cfg.seed}".encode()).digest()
        rng_seed = int.from_bytes(seed_bytes[:8], byteorder="big", signed=False)
        rng = random.Random(rng_seed)
        vec = vectors[node]

        for _ in range(cfg.num_walks):
            cur = node
            prev: tuple[str, UUID] | None = None
            for step in range(cfg.walk_length):
                bucket_key = f"{cur[0]}:{cur[1]}:{step}"
                bucket_bytes = hashlib.sha256(bucket_key.encode()).digest()
                bucket = int.from_bytes(bucket_bytes[:4], byteorder="big", signed=False) % cfg.dim
                vec[bucket] += 1.0 / (step + 1)

                neighbors = ordered_adj.get(cur, [])
                if not neighbors:
                    break
                prev_neighbors = adjacency.get(prev, set()) if prev is not None else set()
                nxt = _choose_next(
                    rng=rng,
                    neighbors=neighbors,
                    prev=prev,
                    prev_neighbors=prev_neighbors,
                    p=cfg.p,
                    q=cfg.q,
                )
                prev, cur = cur, nxt

        norm = math.sqrt(sum(value * value for value in vec))
        if norm > 0:
            vectors[node] = [value / norm for value in vec]

    return vectors


def embedding_hash(vectors: dict[tuple[str, UUID], list[float]]) -> str:
    ordered = [
        [node_type, str(node_id), [round(v, 6) for v in vec]]
        for (node_type, node_id), vec in sorted(
            vectors.items(), key=lambda item: (item[0][0], str(item[0][1]))
        )
    ]
    blob = json.dumps(ordered, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()
