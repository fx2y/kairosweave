"""Trace service: orchestrates trace creation and event appending (C4 §2).

Pure domain orchestration – targets TraceStorePort + AuditPort; no direct SA.
Caller (route) owns session commit + error mapping (D15/TK308).
Idempotency: append_event returns existing event on duplicate idempotency_key.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from kairosweave.trace.domain import (
    SCHEMAS,
    AuditPacket,
    TraceApproval,
    TraceEvent,
    TraceEventValidationError,
    TraceRecord,
    TraceStep,
    validate_event,
)
from kairosweave.trace.ports import AuditPort, TraceStorePort

log = logging.getLogger(__name__)


class TraceService:
    """Thin orchestration for C4 decision-trace lifecycle (N-C0-PORT pattern).

    create_trace: validates required fields → stores via store port.
    append_event: idempotent; validates kind; delegates to store port.
    get_replay: fetches step graph for replay view.
    get_audit: fetch-or-build audit packet (cached by trace_id+view_ver+as_of).
    """

    def __init__(self, store: TraceStorePort, audit: AuditPort) -> None:
        self._store = store
        self._audit = audit

    def create_trace(
        self,
        *,
        policy_id: str,
        policy_ver: int,
        context_bundle_hash: str,
        traceparent: str | None = None,
    ) -> TraceRecord:
        """Create new decision trace. Required: policy_id, policy_ver, context_bundle_hash."""
        if not policy_id:
            raise ValueError("policy_id required")
        if not context_bundle_hash:
            raise ValueError("context_bundle_hash required")
        return self._store.create_trace(
            policy_id=policy_id,
            policy_ver=policy_ver,
            context_bundle_hash=context_bundle_hash,
            traceparent=traceparent,
        )

    def append_event(
        self,
        *,
        trace_id: UUID,
        kind: str,
        payload: dict[str, Any],
        idempotency_key: str,
        ver: int = 1,
    ) -> TraceEvent:
        """Append event; idempotent on idempotency_key. 404 if trace not found.

        Soft payload validation: validates against SCHEMAS allowlist if kind@ver schema exists.
        Route-level kind enforcement via TraceEventKind enum (primary guard).
        """
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        if not idempotency_key:
            raise ValueError("idempotency_key required")
        # Defense-in-depth: validate payload for known kind@version schemas only
        if f"{kind}@v{ver}" in SCHEMAS:
            try:
                validate_event(kind, ver, payload)
            except TraceEventValidationError as exc:
                raise ValueError(str(exc)) from exc
        return self._store.append_event(
            trace_id=trace_id,
            kind=kind,
            payload=payload,
            idempotency_key=idempotency_key,
        )

    def get_trace(self, trace_id: UUID) -> TraceRecord:
        """Fetch trace by id; raises KeyError if not found."""
        record = self._store.get_trace(trace_id)
        if record is None:
            raise KeyError(f"trace {trace_id} not found")
        return record

    def get_replay(self, trace_id: UUID) -> list[TraceStep]:
        """Reconstruct step sequence from events (exact; no computed-only steps)."""
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        return self._store.get_replay_steps(trace_id)

    def list_events(self, trace_id: UUID) -> list[TraceEvent]:
        """Return ordered events for a trace (for GET /traces/{id} event_count)."""
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        return self._store.list_events(trace_id)

    def get_audit(
        self,
        trace_id: UUID,
        *,
        as_of: datetime | None = None,
        view_ver: int = 1,
    ) -> AuditPacket:
        """Fetch cached audit packet or build + cache it (C4 §6)."""
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        normalized_as_of = _normalize_as_of(as_of)
        cached = self._audit.get_audit(trace_id, as_of=normalized_as_of, view_ver=view_ver)
        if cached is not None:
            return cached
        return self._audit.build_and_cache_audit(
            trace_id,
            as_of=normalized_as_of,
            view_ver=view_ver,
        )

    def create_approval(self, *, trace_id: UUID, approver_entity_id: UUID) -> TraceApproval:
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        return self._store.create_approval(
            trace_id=trace_id,
            approver_entity_id=approver_entity_id,
        )

    def decide_approval(
        self,
        *,
        trace_id: UUID,
        approval_id: UUID,
        decision: str,
        reason: str | None = None,
    ) -> TraceApproval:
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        row = self._store.decide_approval(approval_id, decision=decision, reason=reason)
        if row is None or row.trace_id != trace_id:
            raise KeyError(f"approval {approval_id} not found")
        return row

    def list_approvals(self, trace_id: UUID) -> list[TraceApproval]:
        if self._store.get_trace(trace_id) is None:
            raise KeyError(f"trace {trace_id} not found")
        return self._store.list_approvals(trace_id)


def _normalize_as_of(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
