"""Trace bounded context: pure domain types for Cycle-4 decision traces.

A trace is an immutable, append-only ledger of events for a single decision run.
- TraceRecord: mutable-by-append only; state derived from events (never updated)
- TraceEvent: single ordered event; seq monotonically increasing per trace
- TraceStatus: derived view; never stored directly (computed from events)

ADR-NS (N-C0-NS): Distinct from fact.source_run_id (run cohort on facts).
trace.id = decision-trace primary key; fact.source_run_id = content ingestion run id.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


class TraceEventKind(StrEnum):
    """Canonical event kinds (C4 spec §5 minimal set). Extend payload.kind_detail, not this."""

    CONTEXT_BUNDLE_CREATED = "context.bundle.created"
    POLICY_EVAL_STARTED = "policy.eval.started"
    POLICY_EVAL_COMPLETED = "policy.eval.completed"
    EXCEPTION_RAISED = "exception.raised"
    EXCEPTION_APPROVED = "exception.approved"
    EXCEPTION_DENIED = "exception.denied"
    TOOL_CALL_STARTED = "tool.call.started"
    TOOL_CALL_COMPLETED = "tool.call.completed"
    WRITE_PROPOSED = "write.proposed"
    WRITE_COMMITTED = "write.committed"
    OUTCOME_OBSERVED = "outcome.observed"


@dataclass(frozen=True)
class TraceEvent:
    """Single immutable trace event (append-only; never mutated)."""

    trace_id: UUID
    seq: int  # monotonic within trace; unique per (trace_id, seq)
    kind: str  # TraceEventKind value or kind_detail extension
    payload: dict[str, Any]
    idempotency_key: str  # prevents duplicate appends (client-supplied)
    recorded_at: datetime


@dataclass(frozen=True)
class TraceRecord:
    """Trace header – created once; extended via append-only events."""

    id: UUID
    policy_id: str
    policy_ver: int
    context_bundle_hash: str
    traceparent: str | None  # W3C Trace Context propagation
    created_at: datetime


@dataclass
class TraceStep:
    """Materialised step: group of events between started/completed pairs (replay view)."""

    kind: str  # e.g. "tool.call"
    seq_from: int
    seq_to: int
    events: list[TraceEvent] = field(default_factory=list)


@dataclass(frozen=True)
class AuditPacket:
    """Deterministic audit snapshot (C4 §6). Cached by (trace_id, view_ver)."""

    trace_id: UUID
    view_ver: int
    why: dict[str, Any]  # policy eval + exception chain + precedent list
    evidence: list[dict[str, Any]]  # content refs with citations
    facts_as_of: list[dict[str, Any]]  # temporal snapshot at request time
    writes: list[dict[str, Any]]  # linked write events
    as_of: datetime
