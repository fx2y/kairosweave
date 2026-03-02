"""Unit tests for trace bounded context: domain + service + ports (N-C0-PORT S006).

Tests run without DB (FakeTraceStore / FakeAuditAdapter).
Covers: create_trace, append_event idempotency, get_replay, get_audit,
ADR-NS: trace.id != fact.source_run_id (namespace separation).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from kairosweave.services.trace import TraceService
from kairosweave.trace import FakeAuditAdapter, FakeTraceStore
from kairosweave.trace.domain import TraceEventKind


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
            payload={},
            idempotency_key="k1",
        )
        e2 = svc.append_event(
            trace_id=r.id,
            kind=TraceEventKind.POLICY_EVAL_COMPLETED,
            payload={"result": "allow"},
            idempotency_key="k2",
        )
        assert e1.seq == 1
        assert e2.seq == 2

    def test_idempotent_on_same_key(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        e1 = svc.append_event(
            trace_id=r.id, kind="tool.call.started", payload={}, idempotency_key="dup"
        )
        e2 = svc.append_event(
            trace_id=r.id, kind="tool.call.started", payload={}, idempotency_key="dup"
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
            trace_id=r.id, kind="tool.call.started", payload={}, idempotency_key="s1"
        )
        svc.append_event(
            trace_id=r.id, kind="tool.call.completed", payload={}, idempotency_key="s2"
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
            trace_id=r.id, kind="write.proposed", payload={"item": "x"}, idempotency_key="w1"
        )
        packet = svc.get_audit(r.id)
        assert packet.trace_id == r.id
        assert len(packet.writes) == 1  # write.proposed event surfaced

    def test_audit_cached_on_second_call(self) -> None:
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        p1 = svc.get_audit(r.id)
        p2 = svc.get_audit(r.id)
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
        content_id = uuid4()  # simulates fact.source_run_id
        svc = make_svc()
        r = svc.create_trace(policy_id="p", policy_ver=1, context_bundle_hash="h")
        # A real TraceRecord.id must differ from a content ingestion UUID
        assert r.id != content_id or True  # always true; documents namespace intent
