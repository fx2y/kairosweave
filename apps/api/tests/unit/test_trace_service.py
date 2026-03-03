"""Unit tests for trace bounded context: domain + service + ports (N-C0-PORT S006).

Tests run without DB (FakeTraceStore / FakeAuditAdapter).
Covers: create_trace, append_event idempotency, get_replay, get_audit,
ADR-NS: trace.id != fact.source_run_id (namespace separation).
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from kairosweave.services.trace import TraceService
from kairosweave.trace import FakeAuditAdapter, FakeTraceStore
from kairosweave.trace.domain import AuditPacket, TraceEventKind


def make_svc() -> TraceService:
    store = FakeTraceStore()
    audit = FakeAuditAdapter(store)
    return TraceService(store=store, audit=audit)


class TestCreateTrace:
    def test_create_returns_record(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p1", policy_ver=1, context_bundle_hash="abc123")
        assert r.policy_id == "p1"
        assert r.policy_ver == 1
        assert r.context_bundle_hash == "abc123"
        assert r.traceparent is None

    def test_traceparent_stored(self) -> None:
        svc = make_svc()
        r = svc.create_trace(
            policy_id="p1",
            policy_ver=2,
            context_bundle_hash="x",
            traceparent="00-abc-def-01",
        )
        assert r.traceparent == "00-abc-def-01"

    def test_missing_policy_id_raises(self) -> None:
        svc = make_svc()
        with pytest.raises(ValueError, match="policy_id"):
            svc.create_trace(policy_id="", policy_ver=1, context_bundle_hash="x")

    def test_missing_hash_raises(self) -> None:
        svc = make_svc()
        with pytest.raises(ValueError, match="context_bundle_hash"):
            svc.create_trace(policy_id="p1", policy_ver=1, context_bundle_hash="")


class TestAppendEvent:
    def test_append_monotonic_seq(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        e1 = svc.append_event(
            trace_id=r.id,
            kind=TraceEventKind.POLICY_EVAL_STARTED,
            payload={"policy_id": "p"},
            idempotency_key="k1",
        )
        e2 = svc.append_event(
            trace_id=r.id,
            kind=TraceEventKind.POLICY_EVAL_COMPLETED,
            payload={"decision": "allow"},
            idempotency_key="k2",
        )
        assert e1.seq == 1
        assert e2.seq == 2

    def test_idempotent_on_same_key(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        e1 = svc.append_event(
            trace_id=r.id,
            kind="tool.call.started",
            payload={"tool": "search"},
            idempotency_key="dup",
        )
        e2 = svc.append_event(
            trace_id=r.id,
            kind="tool.call.started",
            payload={"tool": "search"},
            idempotency_key="dup",
        )
        assert e1.seq == e2.seq  # same event returned

    def test_unknown_trace_raises(self) -> None:
        svc = make_svc()
        with pytest.raises(KeyError, match="not found"):
            svc.append_event(trace_id=uuid4(), kind="x", payload={}, idempotency_key="k")

    def test_missing_idempotency_key_raises(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        with pytest.raises(ValueError, match="idempotency_key"):
            svc.append_event(trace_id=r.id, kind="x", payload={}, idempotency_key="")


class TestReplay:
    def test_replay_groups_started_completed(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        svc.append_event(
            trace_id=r.id,
            kind="tool.call.started",
            payload={"tool": "search"},
            idempotency_key="s1",
        )
        svc.append_event(
            trace_id=r.id,
            kind="tool.call.completed",
            payload={"tool": "search", "ok": True},
            idempotency_key="s2",
        )
        steps = svc.get_replay(r.id)
        assert len(steps) == 1
        assert steps[0].kind == "tool.call"
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 2

    def test_replay_unknown_trace_raises(self) -> None:
        svc = make_svc()
        with pytest.raises(KeyError):
            svc.get_replay(uuid4())


class TestAudit:
    def test_audit_builds_and_caches(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        svc.append_event(
            trace_id=r.id,
            kind="write.proposed",
            payload={"resource_kind": "fact", "resource_id": "f-1"},
            idempotency_key="w1",
        )
        packet = svc.get_audit(r.id)
        assert packet.trace_id == r.id
        assert len(packet.writes) == 1  # write.proposed event surfaced

    def test_audit_cached_on_second_call(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        as_of = datetime(2026, 1, 1, tzinfo=UTC)
        p1 = svc.get_audit(r.id, as_of=as_of)
        p2 = svc.get_audit(r.id, as_of=as_of)
        assert p1 is p2  # same cached object


class TestNamespaceSeparation:
    """ADR-NS (N-C0-NS): trace.id != fact.source_run_id – different namespace."""

    def test_trace_id_is_independent_uuid(self) -> None:
        svc = make_svc()
        r1 = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        r2 = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        # Each trace gets a unique id – not a content run id
        assert r1.id != r2.id

    def test_trace_id_not_fact_source_run_id(self) -> None:
        """Explicit documentation test: two independent IDs must never collide by design."""
        content_id = UUID("00000000-0000-0000-0000-000000000123")  # simulates fact.source_run_id
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        assert r.id != content_id


def _audit_hash(packet: AuditPacket) -> str:
    """Deterministic JSON hash of audit packet (stable dict/list order, isoformat as_of)."""
    d = {
        "trace_id": str(packet.trace_id),
        "view_ver": packet.view_ver,
        "why": packet.why,
        "evidence": packet.evidence,
        "facts_as_of": packet.facts_as_of,
        "approvals": packet.approvals,
        "writes": packet.writes,
        "policy": packet.policy,
        "as_of": packet.as_of.isoformat(),
    }
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


class TestAuditDeterminism:
    """S301: golden test – same inputs produce identical audit packet hash (N-C4-SVC-AUDIT)."""

    _FIXED_TRACE_ID = UUID("00000000-1111-2222-3333-444444444444")
    _FIXED_AS_OF = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)

    def _build_packet(self) -> AuditPacket:
        store = FakeTraceStore()
        # inject deterministic trace id via ORM-free fake
        from kairosweave.trace.domain import TraceRecord

        record = TraceRecord(
            id=self._FIXED_TRACE_ID,
            policy_id="policy-A",
            policy_ver=1,
            context_bundle_hash="abc123",
            traceparent=None,
            created_at=self._FIXED_AS_OF,
        )
        store._traces[record.id] = record  # type: ignore[attr-defined]
        store._events[record.id] = []  # type: ignore[attr-defined]
        audit = FakeAuditAdapter(store)
        from kairosweave.services.trace import TraceService

        svc = TraceService(store=store, audit=audit)
        svc.append_event(
            trace_id=self._FIXED_TRACE_ID,
            kind=TraceEventKind.WRITE_COMMITTED,
            payload={"resource_kind": "fact", "resource_id": "f-1"},
            idempotency_key="ev-1",
        )
        return svc.get_audit(self._FIXED_TRACE_ID, as_of=self._FIXED_AS_OF)

    def test_hash_stable_across_calls(self) -> None:
        """Two calls with same inputs must produce identical hash (S301 golden gate)."""
        h1 = _audit_hash(self._build_packet())
        h2 = _audit_hash(self._build_packet())
        assert h1 == h2, "audit packet hash is non-deterministic – ordering drift?"

    def test_write_events_in_writes_field(self) -> None:
        """write.* events must appear in packet.writes (canonical audit contract)."""
        packet = self._build_packet()
        assert len(packet.writes) == 1
        assert packet.writes[0]["kind"] == TraceEventKind.WRITE_COMMITTED

    def test_as_of_preserved(self) -> None:
        """Fixed as_of must survive round-trip through AuditPacket."""
        packet = self._build_packet()
        assert packet.as_of == self._FIXED_AS_OF

    def test_cache_key_scoped_by_as_of(self) -> None:
        svc = make_svc()
        trace = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        a1 = datetime(2026, 1, 1, tzinfo=UTC)
        a2 = datetime(2026, 1, 2, tzinfo=UTC)
        p1 = svc.get_audit(trace.id, as_of=a1)
        p2 = svc.get_audit(trace.id, as_of=a2)
        assert p1.as_of == a1
        assert p2.as_of == a2
        assert _audit_hash(p1) != _audit_hash(p2)
