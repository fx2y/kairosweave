"""World-model bounded context: ports for Cycle-6 trajectory embeddings + simulation.

World-model bet: node2vec-style biased walks on decision graph → embeddings → outcomes → eval.
All I/O goes through WorldModelPort; concrete graph/embedding logic in infra.

Ports:
- WorldModelPort: query world-model for similar precedents via structural similarity
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable
from uuid import UUID


@runtime_checkable
class WorldModelPort(Protocol):
    """Query port for world-model graph embeddings (N-C0-PORT/C6)."""

    def find_similar(
        self,
        *,
        node_id: UUID,
        node_type: str,
        k: int = 10,
        as_of_snapshot: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return top-k structurally similar nodes via trajectory embedding ANN."""
        ...

    def get_simulation_delta(
        self,
        *,
        action_id: UUID,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Predict outcome delta for action by aggregating nearest precedents (C6§CF)."""
        ...


class FakeWorldModelAdapter:
    """In-memory WorldModelPort for unit tests (N-C0-PORT step S006)."""

    def find_similar(
        self,
        *,
        node_id: UUID,
        node_type: str,
        k: int = 10,
        as_of_snapshot: str | None = None,
    ) -> list[dict[str, Any]]:
        return []

    def get_simulation_delta(
        self,
        *,
        action_id: UUID,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        return {"delta": 0.0, "based_on": [], "confidence": 0.0}
