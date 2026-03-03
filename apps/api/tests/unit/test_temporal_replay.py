from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from uuid import UUID

from kairosweave.temporal.activities import TraceActivities
from kairosweave.temporal.types import (
    TRACE_RUN_PATCH_ID,
    TRACE_RUN_QUERY_STATE,
    EmitTraceEventInput,
    TraceRunInput,
)
from kairosweave.temporal.workflow import TraceRunWorkflow
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker


@dataclass
class FakeEmitter:
    events: list[EmitTraceEventInput] = field(default_factory=list)

    def emit(self, request: EmitTraceEventInput) -> dict[str, object]:
        self.events.append(request)
        return {"seq": len(self.events), "kind": request.kind}


def test_trace_run_workflow_replays_cleanly() -> None:
    async def _run() -> None:
        emitter = FakeEmitter()
        activities = TraceActivities(emitter)

        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue="trace-replay-test",
                workflows=[TraceRunWorkflow],
                activities=[activities.emit_trace_event],
            ):
                handle = await env.client.start_workflow(
                    TraceRunWorkflow.run,
                    TraceRunInput(
                        trace_id=UUID("00000000-0000-0000-0000-000000000111"),
                        policy_id="policy.trace",
                        policy_ver=1,
                        context_bundle_hash="ctx-111",
                    ),
                    id="trace-run-replay-test",
                    task_queue="trace-replay-test",
                )
                result = await handle.result()
                state = await handle.query(TRACE_RUN_QUERY_STATE)
                history = await handle.fetch_history()

        assert result["status"] == "completed"
        assert state["applied_patches"] == [TRACE_RUN_PATCH_ID]
        assert [event.kind for event in emitter.events] == [
            "context.bundle.created",
            "policy.eval.started",
            "policy.eval.completed",
        ]
        assert result["last_seq"] == 3

        await Replayer(workflows=[TraceRunWorkflow]).replay_workflow(history)

    asyncio.run(_run())


def test_trace_run_query_state_matches_emitted_events() -> None:
    async def _run() -> None:
        emitter = FakeEmitter()
        activities = TraceActivities(emitter)

        async with await WorkflowEnvironment.start_time_skipping() as env:
            async with Worker(
                env.client,
                task_queue="trace-query-test",
                workflows=[TraceRunWorkflow],
                activities=[activities.emit_trace_event],
            ):
                handle = await env.client.start_workflow(
                    TraceRunWorkflow.run,
                    TraceRunInput(
                        trace_id=UUID("00000000-0000-0000-0000-000000000112"),
                        policy_id="policy.trace",
                        policy_ver=2,
                        context_bundle_hash="ctx-222",
                    ),
                    id="trace-run-query-test",
                    task_queue="trace-query-test",
                )
                await handle.result()
                state = await handle.query(TRACE_RUN_QUERY_STATE)

        assert state == {
            "trace_id": "00000000-0000-0000-0000-000000000112",
            "status": "completed",
            "emitted_kinds": [
                "context.bundle.created",
                "policy.eval.started",
                "policy.eval.completed",
            ],
            "last_seq": 3,
            "applied_patches": [TRACE_RUN_PATCH_ID],
        }

    asyncio.run(_run())
