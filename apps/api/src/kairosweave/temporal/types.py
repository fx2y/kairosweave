from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
from uuid import UUID

TRACE_RUN_PATCH_ID = "trace-run-v1"
TRACE_RUN_QUERY_STATE = "state"
TRACE_RUN_SIGNAL_RECORD = "record"


@dataclass(frozen=True)
class TraceRunInput:
    trace_id: UUID
    policy_id: str
    policy_ver: int
    context_bundle_hash: str

    def to_payload(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["trace_id"] = str(self.trace_id)
        return payload


@dataclass(frozen=True)
class EmitTraceEventInput:
    trace_id: UUID
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str = ""

    def to_payload(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["trace_id"] = str(self.trace_id)
        return payload


@dataclass(frozen=True)
class TraceRunState:
    trace_id: UUID
    status: str
    emitted_kinds: tuple[str, ...]
    last_seq: int | None
    applied_patches: tuple[str, ...] = ()

    def to_payload(self) -> dict[str, Any]:
        return {
            "trace_id": str(self.trace_id),
            "status": self.status,
            "emitted_kinds": list(self.emitted_kinds),
            "last_seq": self.last_seq,
            "applied_patches": list(self.applied_patches),
        }
