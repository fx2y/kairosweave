from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import workflow

from kairosweave.temporal.types import (
    TRACE_RUN_PATCH_ID,
    TRACE_RUN_QUERY_STATE,
    TRACE_RUN_SIGNAL_RECORD,
    EmitTraceEventInput,
    TraceRunInput,
    TraceRunState,
)
from kairosweave.trace.domain import TraceEventKind

with workflow.unsafe.imports_passed_through():
    from uuid import UUID


@workflow.defn(name="trace-run")
class TraceRunWorkflow:
    def __init__(self) -> None:
        self._trace_id: UUID | None = None
        self._status = "pending"
        self._emitted_kinds: list[str] = []
        self._last_seq: int | None = None
        self._applied_patches: list[str] = []

    @workflow.run
    async def run(self, request: TraceRunInput) -> dict[str, Any]:
        self._trace_id = request.trace_id
        self._status = "running"
        if workflow.patched(TRACE_RUN_PATCH_ID):
            self._applied_patches.append(TRACE_RUN_PATCH_ID)

        await self._emit(
            TraceEventKind.CONTEXT_BUNDLE_CREATED,
            {
                "context_bundle_hash": request.context_bundle_hash,
                "policy_id": request.policy_id,
                "policy_ver": request.policy_ver,
            },
            "context",
        )
        await self._emit(
            TraceEventKind.POLICY_EVAL_STARTED,
            {"policy_id": request.policy_id, "policy_ver": request.policy_ver},
            "policy-started",
        )
        await self._emit(
            TraceEventKind.POLICY_EVAL_COMPLETED,
            {
                "decision": "allow",
                "policy_id": request.policy_id,
                "policy_ver": request.policy_ver,
            },
            "policy-completed",
        )

        self._status = "completed"
        return self._state().to_payload()

    @workflow.signal(name=TRACE_RUN_SIGNAL_RECORD)
    async def record(self, request: EmitTraceEventInput) -> None:
        await self._emit(request.kind, request.payload, request.idempotency_key)

    @workflow.query(name=TRACE_RUN_QUERY_STATE)
    def state(self) -> dict[str, Any]:
        return self._state().to_payload()

    async def _emit(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> None:
        trace_id = self._trace_id
        if trace_id is None:
            raise RuntimeError("trace_id unavailable before workflow start")
        result = await workflow.execute_activity(
            "emit_trace_event",
            EmitTraceEventInput(
                trace_id=trace_id,
                kind=kind,
                payload=payload,
                idempotency_key=idempotency_key,
            ),
            start_to_close_timeout=timedelta(seconds=30),
        )
        seq = result.get("seq")
        self._emitted_kinds.append(kind)
        if isinstance(seq, int):
            self._last_seq = seq

    def _state(self) -> TraceRunState:
        if self._trace_id is None:
            raise RuntimeError("workflow state requested before run")
        return TraceRunState(
            trace_id=self._trace_id,
            status=self._status,
            emitted_kinds=tuple(self._emitted_kinds),
            last_seq=self._last_seq,
            applied_patches=tuple(self._applied_patches),
        )
