"""World-model bounded context: public API surface.

Exposes ports for Cycle-6 structural embeddings + simulation.
Concrete node2vec/graph logic lives in infra (not here).
"""

from kairosweave.worldmodel.ports import FakeWorldModelAdapter, WorldModelPort

__all__ = ["FakeWorldModelAdapter", "WorldModelPort"]
