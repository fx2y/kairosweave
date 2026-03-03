"""Golden tests for trace replay projector (N-C4-SVC-REPLAY / S12).

Verifies:
1. group_steps() produces exact step boundaries for known event sequences.
2. Singleton events (no pair) appear as single-event steps.
3. Interleaved events within a step are captured correctly.
4. Unmatched started (no completed) emitted as singleton step.

These tests are pure (no DB/IO) and serve as regression guards against ordering drift.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from kairosweave.trace.domain import (
    SCHEMAS,
    TraceEvent,
    TraceEventKind,
    TraceEventValidationError,
    group_steps,
    validate_event,
)


def _ev(seq: int, kind: str, ikey: str | None = None) -> TraceEvent:
    return TraceEvent(
        trace_id=uuid4(),
        seq=seq,
        kind=kind,
        payload={},
        idempotency_key=ikey or f"k{seq}",
        recorded_at=datetime.now(tz=UTC),
    )


class TestGroupSteps:
    def test_matched_pair_produces_one_step(self) -> None:
        events = [
            _ev(1, "tool.call.started"),
            _ev(2, "tool.call.completed"),
        ]
        steps = group_steps(events)
        assert len(steps) == 1
        assert steps[0].kind == "tool.call"
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 2
        assert len(steps[0].events) == 2

    def test_singleton_non_pair_emitted_as_step(self) -> None:
        events = [_ev(1, "context.bundle.created")]
        steps = group_steps(events)
        assert len(steps) == 1
        assert steps[0].kind == "context.bundle.created"
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 1

    def test_multiple_pairs_ordered(self) -> None:
        events = [
            _ev(1, "policy.eval.started"),
            _ev(2, "policy.eval.completed"),
            _ev(3, "tool.call.started"),
            _ev(4, "tool.call.completed"),
        ]
        steps = group_steps(events)
        assert len(steps) == 2
        assert steps[0].kind == "policy.eval"
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 2
        assert steps[1].kind == "tool.call"
        assert steps[1].seq_from == 3
        assert steps[1].seq_to == 4

    def test_intermediate_events_captured_in_step(self) -> None:
        events = [
            _ev(1, "tool.call.started"),
            _ev(2, "outcome.observed"),  # mid-step event
            _ev(3, "tool.call.completed"),
        ]
        steps = group_steps(events)
        assert len(steps) == 1
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 3
        assert len(steps[0].events) == 3

    def test_unmatched_started_emitted_as_singleton(self) -> None:
        """Started with no completed must not be silently dropped (S12 regression guard)."""
        events = [
            _ev(1, "tool.call.started"),
            # no completed
        ]
        steps = group_steps(events)
        assert len(steps) == 1
        assert steps[0].seq_from == 1
        assert steps[0].seq_to == 1

    def test_empty_events_returns_empty(self) -> None:
        assert group_steps([]) == []

    def test_golden_full_sequence(self) -> None:
        """Golden fixture: exact expected steps for seeded trace events."""
        events = [
            _ev(1, "context.bundle.created"),
            _ev(2, "policy.eval.started"),
            _ev(3, "exception.raised"),  # mid-step singleton captured in step
            _ev(4, "policy.eval.completed"),
            _ev(5, "write.proposed"),
            _ev(6, "write.committed"),
        ]
        steps = group_steps(events)
        assert len(steps) == 4  # singleton + pair + singleton + singleton
        assert steps[0].kind == "context.bundle.created"
        assert steps[1].kind == "policy.eval"
        assert steps[1].seq_from == 2
        assert steps[1].seq_to == 4
        assert steps[1].events[1].kind == "exception.raised"  # mid captured
        assert steps[2].kind == "write.proposed"
        assert steps[3].kind == "write.committed"


class TestValidateEvent:
    def test_known_kind_valid_payload_passes(self) -> None:
        validate_event(TraceEventKind.POLICY_EVAL_STARTED, ver=1, payload={"policy_id": "p1"})
        validate_event(TraceEventKind.TOOL_CALL_COMPLETED, ver=1, payload={"result": "ok"})

    def test_frozen_schema_rejects_missing_required_fields(self) -> None:
        with pytest.raises(TraceEventValidationError, match="payload schema mismatch"):
            validate_event(TraceEventKind.WRITE_COMMITTED, ver=1, payload={"resource_kind": "fact"})

    def test_unknown_kind_raises(self) -> None:
        with pytest.raises(TraceEventValidationError, match="unknown"):
            validate_event("unknown.event.kind", ver=1, payload={})

    def test_unknown_version_raises(self) -> None:
        with pytest.raises(TraceEventValidationError, match="unknown"):
            validate_event(TraceEventKind.OUTCOME_OBSERVED, ver=99, payload={})

    def test_schemas_covers_all_kinds(self) -> None:
        """Every TraceEventKind must have a v1 schema entry."""
        for kind in TraceEventKind:
            assert f"{kind}@v1" in SCHEMAS, f"missing schema for {kind}@v1"
