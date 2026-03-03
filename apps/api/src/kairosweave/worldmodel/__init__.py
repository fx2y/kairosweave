"""World-model bounded context: public API surface.

Exposes ports + pure domain helpers for Cycle-6 structural embeddings + simulation.
"""

from kairosweave.worldmodel.domain import (
    DEFAULT_SIMILARITY_WEIGHTS,
    EmbeddingConfig,
    SimilarityWeights,
)
from kairosweave.worldmodel.ports import FakeWorldModelAdapter, WorldModelPort

__all__ = [
    "DEFAULT_SIMILARITY_WEIGHTS",
    "EmbeddingConfig",
    "FakeWorldModelAdapter",
    "SimilarityWeights",
    "WorldModelPort",
]
