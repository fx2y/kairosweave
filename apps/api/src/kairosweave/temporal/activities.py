from __future__ import annotations

from typing import Protocol, runtime_checkable

from temporalio import activity

from kairosweave.temporal.types import EmitTraceEventInput


@runtime_checkable
class TraceEventEmitter(Protocol):
    def emit(self, request: EmitTraceEventInput) -> dict[str, object]: ...


class TraceActivities:
    def __init__(self, emitter: TraceEventEmitter) -> None:
        self._emitter = emitter

    @activity.defn(name="emit_trace_event")
    async def emit_trace_event(self, request: EmitTraceEventInput) -> dict[str, object]:
        return self._emitter.emit(request)
