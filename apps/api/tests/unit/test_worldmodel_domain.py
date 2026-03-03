from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from kairosweave.worldmodel.domain import (
    EmbeddingConfig,
    blend_similarity,
    embedding_hash,
    graph_hash,
    train_structural_embeddings,
)


def _edges() -> list[tuple[str, UUID, str, UUID, float]]:
    a = UUID("00000000-0000-0000-0000-0000000000a1")
    b = UUID("00000000-0000-0000-0000-0000000000b2")
    c = UUID("00000000-0000-0000-0000-0000000000c3")
    return [
        ("trace", a, "step", b, 1.0),
        ("step", b, "fact", c, 1.0),
    ]


def test_graph_hash_order_independent() -> None:
    as_of = datetime(2026, 1, 15, tzinfo=UTC)
    h1 = graph_hash(_edges(), as_of=as_of)
    h2 = graph_hash(list(reversed(_edges())), as_of=as_of)
    assert h1 == h2


def test_structural_embedding_determinism() -> None:
    cfg = EmbeddingConfig(seed=42)
    v1 = train_structural_embeddings(_edges(), cfg=cfg)
    v2 = train_structural_embeddings(_edges(), cfg=cfg)

    assert embedding_hash(v1) == embedding_hash(v2)
    assert v1.keys() == v2.keys()
    for key in v1:
        assert v1[key] == v2[key]


def test_similarity_blend_deterministic() -> None:
    n1 = ("trace", UUID("00000000-0000-0000-0000-000000000001"))
    n2 = ("trace", UUID("00000000-0000-0000-0000-000000000002"))

    scored = blend_similarity(
        struct_scores={n1: 0.8, n2: 0.4},
        sem_scores={n1: 0.2, n2: 0.7},
        time_scores={n1: 10.0, n2: 5.0},
        policy_scores={n1: 1.0, n2: 0.0},
    )
    assert scored[n1] > scored[n2]
