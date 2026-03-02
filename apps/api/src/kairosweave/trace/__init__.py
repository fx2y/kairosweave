"""Trace bounded context: public API surface.

Re-exports domain types and ports for consumers.
Internal infra (DB repos) NOT exported here – depend on ports, not concrete impls.
"""

from kairosweave.trace.domain import (
    AuditPacket,
    TraceEvent,
    TraceEventKind,
    TraceRecord,
    TraceStep,
)
from kairosweave.trace.ports import AuditPort, FakeAuditAdapter, FakeTraceStore, TraceStorePort

__all__ = [
    "AuditPacket",
    "AuditPort",
    "FakeAuditAdapter",
    "FakeTraceStore",
    "TraceEvent",
    "TraceEventKind",
    "TraceRecord",
    "TraceStep",
    "TraceStorePort",
]
