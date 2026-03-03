"""Trace bounded context: dependency-inversion ports (Protocol interfaces).

All services in the trace context depend on these ports, not concrete infra.
Fake implementations live alongside for unit testing without DB/Temporal.

Ports:
- TraceStorePort: persist/fetch trace records and events
- AuditPort: build and cache audit packets
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable
from uuid import UUID, uuid4

from kairosweave.trace.domain import (
    AuditPacket,
    TraceApproval,
    TraceEvent,
    TraceRecord,
    TraceStep,
    group_steps,
)


@runtime_checkable
class TraceStorePort(Protocol):
    """Persistence port for trace records and events (N-C0-PORT/D5)."""

    def create_trace(
        self,
        *,
        policy_id: str,
        policy_ver: int,
        context_bundle_hash: str,
        traceparent: str | None = None,
    ) -> TraceRecord: ...

    def append_event(
        self,
        *,
        trace_id: UUID,
        kind: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> TraceEvent: ...

    def get_trace(self, trace_id: UUID) -> TraceRecord | None: ...

    def list_events(self, trace_id: UUID) -> list[TraceEvent]: ...

    def get_replay_steps(self, trace_id: UUID) -> list[TraceStep]: ...

    def create_approval(
        self,
        *,
        trace_id: UUID,
        approver_entity_id: UUID,
    ) -> TraceApproval: ...

    def decide_approval(
        self,
        approval_id: UUID,
        *,
        decision: str,
        reason: str | None = None,
    ) -> TraceApproval | None: ...

    def list_approvals(self, trace_id: UUID) -> list[TraceApproval]: ...


@runtime_checkable
class AuditPort(Protocol):
    """Audit packet assembly + cache port (N-C0-PORT/C4§6)."""

    def get_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket | None: ...

    def build_and_cache_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket: ...


# ---------------------------------------------------------------------------
# Fake implementations for unit tests (N-C0-PORT step S006)
# ---------------------------------------------------------------------------


class FakeTraceStore:
    """In-memory TraceStorePort for unit testing without DB."""

    def __init__(self) -> None:
        self._traces: dict[UUID, TraceRecord] = {}
        self._events: dict[UUID, list[TraceEvent]] = {}
        self._ikeys: set[str] = set()
        self._approvals: dict[UUID, TraceApproval] = {}

    def create_trace(
        self,
        *,
        policy_id: str,
        policy_ver: int,
        context_bundle_hash: str,
        traceparent: str | None = None,
    ) -> TraceRecord:
        record = TraceRecord(
            id=uuid4(),
            policy_id=policy_id,
            policy_ver=policy_ver,
            context_bundle_hash=context_bundle_hash,
            traceparent=traceparent,
            created_at=datetime.now(tz=UTC),
        )
        self._traces[record.id] = record
        self._events[record.id] = []
        return record

    def append_event(
        self,
        *,
        trace_id: UUID,
        kind: str,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> TraceEvent:
        if idempotency_key in self._ikeys:
            # idempotent: return existing event with this key
            for ev in self._events.get(trace_id, []):
                if ev.idempotency_key == idempotency_key:
                    return ev
        events = self._events.setdefault(trace_id, [])
        seq = len(events) + 1
        event = TraceEvent(
            trace_id=trace_id,
            seq=seq,
            kind=kind,
            payload=payload,
            idempotency_key=idempotency_key,
            recorded_at=datetime.now(tz=UTC),
        )
        events.append(event)
        self._ikeys.add(idempotency_key)
        return event

    def get_trace(self, trace_id: UUID) -> TraceRecord | None:
        return self._traces.get(trace_id)

    def list_events(self, trace_id: UUID) -> list[TraceEvent]:
        return list(self._events.get(trace_id, []))

    def get_replay_steps(self, trace_id: UUID) -> list[TraceStep]:
        """Group started/completed event pairs into replay steps via pure projector."""
        return group_steps(self.list_events(trace_id))

    def create_approval(
        self,
        *,
        trace_id: UUID,
        approver_entity_id: UUID,
    ) -> TraceApproval:
        row = TraceApproval(
            id=uuid4(),
            trace_id=trace_id,
            requested_at=datetime.now(tz=UTC),
            approver_entity_id=approver_entity_id,
            decided_at=None,
            decision=None,
            reason=None,
        )
        self._approvals[row.id] = row
        return row

    def decide_approval(
        self,
        approval_id: UUID,
        *,
        decision: str,
        reason: str | None = None,
    ) -> TraceApproval | None:
        row = self._approvals.get(approval_id)
        if row is None:
            return None
        if row.decision is not None:
            return row
        updated = TraceApproval(
            id=row.id,
            trace_id=row.trace_id,
            requested_at=row.requested_at,
            approver_entity_id=row.approver_entity_id,
            decided_at=datetime.now(tz=UTC),
            decision=decision,
            reason=reason,
        )
        self._approvals[approval_id] = updated
        return updated

    def list_approvals(self, trace_id: UUID) -> list[TraceApproval]:
        rows = [row for row in self._approvals.values() if row.trace_id == trace_id]
        return sorted(rows, key=lambda row: row.requested_at)


class FakeAuditAdapter:
    """In-memory AuditPort for unit testing."""

    def __init__(self, store: TraceStorePort) -> None:
        self._store = store
        self._cache: dict[str, AuditPacket] = {}

    @staticmethod
    def _cache_key(trace_id: UUID, view_ver: int, as_of: datetime) -> str:
        return f"{trace_id}:{view_ver}:{as_of.isoformat()}"

    def get_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket | None:
        if as_of is None:
            return None
        return self._cache.get(self._cache_key(trace_id, view_ver, as_of))

    def build_and_cache_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket:
        effective_as_of = as_of or datetime.now(tz=UTC)
        key = self._cache_key(trace_id, view_ver, effective_as_of)
        if key in self._cache:
            return self._cache[key]
        events = self._store.list_events(trace_id)
        packet = AuditPacket(
            trace_id=trace_id,
            view_ver=view_ver,
            why={
                "event_count": len(events),
                "approval_count": len(self._store.list_approvals(trace_id)),
            },
            evidence=[],
            facts_as_of=[],
            approvals=[
                {
                    "id": str(row.id),
                    "requested_at": row.requested_at.isoformat(),
                    "approver_entity_id": str(row.approver_entity_id),
                    "decided_at": row.decided_at.isoformat() if row.decided_at else None,
                    "decision": row.decision,
                    "reason": row.reason,
                }
                for row in self._store.list_approvals(trace_id)
            ],
            writes=[
                {"seq": e.seq, "kind": e.kind, "payload": e.payload}
                for e in events
                if e.kind.startswith("write.")
            ],
            policy={},
            as_of=effective_as_of,
        )
        self._cache[key] = packet
        return packet
