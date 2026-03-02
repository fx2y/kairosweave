"""Temporal bounded context: public API surface.

Exposes Workflow ports for Cycle-4 Temporal orchestration.
Concrete Temporal SDK wiring lives in infra (not here).
"""

from kairosweave.temporal.ports import FakeWorkflowAdapter, NoopWorkflowAdapter, WorkflowPort

__all__ = ["FakeWorkflowAdapter", "NoopWorkflowAdapter", "WorkflowPort"]
