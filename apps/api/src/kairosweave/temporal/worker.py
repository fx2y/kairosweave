from __future__ import annotations

from temporalio.client import Client
from temporalio.worker import Worker

from kairosweave.infra.db import SessionFactory
from kairosweave.temporal.activities import TraceActivities
from kairosweave.temporal.runtime import ServiceTraceEventEmitter
from kairosweave.temporal.workflow import TraceRunWorkflow


async def build_worker(
    *,
    address: str,
    namespace: str,
    task_queue: str,
    session_factory: SessionFactory,
) -> Worker:
    client = await Client.connect(address, namespace=namespace)
    activities = TraceActivities(ServiceTraceEventEmitter(session_factory))
    return Worker(
        client,
        task_queue=task_queue,
        workflows=[TraceRunWorkflow],
        activities=[activities.emit_trace_event],
    )
