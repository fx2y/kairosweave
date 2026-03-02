"""Temporal bounded context: Workflow orchestration ports (Cycle-4 §3).

Temporal is the durable run engine. All I/O must happen in Activities.
Workflow code must be deterministic (no network/random/time.now).
Version changes must use Temporal patched() guard.

Ports:
- WorkflowPort: submit + query Temporal workflows (injected adapter)
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable
from uuid import UUID


@runtime_checkable
class WorkflowPort(Protocol):
    """Dependency-inversion port for Temporal workflow submission (N-C0-PORT)."""

    async def start_trace_run(
        self,
        trace_id: UUID,
        payload: dict[str, Any],
    ) -> str:
        """Submit TraceRun workflow; return workflow_id."""
        ...

    async def signal_trace_run(
        self,
        trace_id: UUID,
        signal_name: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        """Send signal to running TraceRun workflow."""
        ...

    async def query_trace_run(
        self,
        trace_id: UUID,
        query_name: str,
    ) -> Any:
        """Query workflow state (read-only)."""
        ...


class NoopWorkflowAdapter:
    """Stub WorkflowPort for environments without Temporal (unit tests, local dev w/o temporal).

    Raises RuntimeError if called; replace with real adapter in production deps.
    """

    async def start_trace_run(self, trace_id: UUID, payload: dict[str, Any]) -> str:
        raise RuntimeError("Temporal not configured – wire a real WorkflowPort adapter")

    async def signal_trace_run(
        self, trace_id: UUID, signal_name: str, payload: dict[str, Any] | None = None
    ) -> None:
        raise RuntimeError("Temporal not configured – wire a real WorkflowPort adapter")

    async def query_trace_run(self, trace_id: UUID, query_name: str) -> Any:
        raise RuntimeError("Temporal not configured – wire a real WorkflowPort adapter")


class FakeWorkflowAdapter:
    """In-memory WorkflowPort for unit tests (N-C0-PORT step S006)."""

    def __init__(self) -> None:
        self.started: list[dict[str, Any]] = []
        self.signals: list[dict[str, Any]] = []

    async def start_trace_run(self, trace_id: UUID, payload: dict[str, Any]) -> str:
        wf_id = f"trace-run-{trace_id}"
        self.started.append({"trace_id": str(trace_id), "payload": payload, "wf_id": wf_id})
        return wf_id

    async def signal_trace_run(
        self, trace_id: UUID, signal_name: str, payload: dict[str, Any] | None = None
    ) -> None:
        self.signals.append({"trace_id": str(trace_id), "signal": signal_name, "data": payload})

    async def query_trace_run(self, trace_id: UUID, query_name: str) -> Any:
        return {"status": "fake", "trace_id": str(trace_id), "query": query_name}
