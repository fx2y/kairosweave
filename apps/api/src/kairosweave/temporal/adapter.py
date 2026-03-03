from __future__ import annotations

from typing import Any
from uuid import UUID

from temporalio.client import Client

from kairosweave.temporal.types import (
    TRACE_RUN_QUERY_STATE,
    TRACE_RUN_SIGNAL_RECORD,
    TraceRunInput,
)
from kairosweave.temporal.workflow import TraceRunWorkflow


class TemporalWorkflowAdapter:
    def __init__(self, *, address: str, namespace: str, task_queue: str) -> None:
        self._address = address
        self._namespace = namespace
        self._task_queue = task_queue
        self._client: Client | None = None

    async def start_trace_run(self, trace_id: UUID, payload: dict[str, Any]) -> str:
        client = await self._get_client()
        request = TraceRunInput(
            trace_id=trace_id,
            policy_id=str(payload["policy_id"]),
            policy_ver=int(payload["policy_ver"]),
            context_bundle_hash=str(payload["context_bundle_hash"]),
        )
        handle = await client.start_workflow(
            TraceRunWorkflow.run,
            request,
            id=self._workflow_id(trace_id),
            task_queue=self._task_queue,
        )
        return handle.id

    async def signal_trace_run(
        self,
        trace_id: UUID,
        signal_name: str,
        payload: dict[str, Any] | None = None,
    ) -> None:
        handle = await self._get_handle(trace_id)
        await handle.signal(signal_name or TRACE_RUN_SIGNAL_RECORD, payload or {})

    async def query_trace_run(self, trace_id: UUID, query_name: str) -> Any:
        handle = await self._get_handle(trace_id)
        return await handle.query(query_name or TRACE_RUN_QUERY_STATE)

    async def _get_client(self) -> Client:
        if self._client is None:
            self._client = await Client.connect(
                self._address,
                namespace=self._namespace,
            )
        return self._client

    async def _get_handle(self, trace_id: UUID):
        client = await self._get_client()
        return client.get_workflow_handle(self._workflow_id(trace_id))

    @staticmethod
    def _workflow_id(trace_id: UUID) -> str:
        return f"trace-run-{trace_id}"
