"""Trace API routes: C4 decision-trace ledger surface (N-C0-CONTRACT/C4§2).

Endpoints:
  POST /traces                      → create trace (201 + trace_id + traceparent)
  POST /traces/{trace_id}/events    → append event (201 idempotent)
  GET  /traces/{trace_id}           → materialized trace view
  GET  /traces/{trace_id}/replay    → step graph reconstructed from events
  GET  /traces/{trace_id}/audit     → deterministic audit packet

Response matrix (pre-defined for contract freeze N-C0-CONTRACT):
  201: created resource
  200: existing resource / query result
  400: malformed body / missing required field
  404: trace_id not found
  422: invalid request spec (schema rejection)
  500: Problem envelope (unhandled)

ADR-NS (N-C0-NS): trace_id here = C4 decision-trace UUID; NOT fact.source_run_id.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from kairosweave.api.deps import get_session, get_trace_service
from kairosweave.api.schemas import Problem
from kairosweave.domain.sanitize import sanitize_json
from kairosweave.services.trace import TraceService
from kairosweave.trace.correlation import annotate_current_span, resolve_traceparent
from kairosweave.trace.domain import TraceEventKind
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/traces", tags=["traces"])
_HEADER_SAFE_PATTERN = r"^[ -~]+$"

# ---------------------------------------------------------------------------
# Request / response schemas (stub; enriched in C4 implementation)
# ---------------------------------------------------------------------------

_PROBLEM = {"model": Problem}
_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {"description": "Malformed request body or missing required field", **_PROBLEM},
    404: {"description": "Trace not found", **_PROBLEM},
    422: {"description": "Invalid request spec", **_PROBLEM},
}


class TraceCreateIn(BaseModel):
    """Create a decision trace (C4 §2). All three fields required."""

    # pattern excludes null bytes (\x00) which PostgreSQL TEXT rejects (invalid byte sequence)
    policy_id: str = Field(min_length=1, max_length=256, pattern=r"^[^\x00]+$")
    # le=2**53-1: max exact float64 int; prevents Pydantic int_parsing_size when
    # schemathesis serializes BIGINT_MAX as float (9.22e18 → JSON float → Pydantic error)
    policy_ver: int = Field(ge=1, le=9007199254740991)
    context_bundle_hash: str = Field(min_length=1, max_length=512, pattern=r"^[^\x00]+$")
    traceparent: str | None = Field(
        None,
        max_length=128,
        pattern=_HEADER_SAFE_PATTERN,
        description="W3C Trace Context traceparent header",
    )


class TraceCreateOut(BaseModel):
    """201 response for POST /traces."""

    id: UUID
    policy_id: str
    policy_ver: int
    context_bundle_hash: str
    traceparent: str | None
    created_at: datetime


class TraceEventIn(BaseModel):
    """Append an event to a trace (C4 §2).

    kind: must be a known TraceEventKind value (frozen allowlist; use payload.kind_detail for ext).
    """

    kind: TraceEventKind = Field(description="Canonical event kind from TraceEventKind allowlist")
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1, max_length=512)


class TraceEventOut(BaseModel):
    """201 response for POST /traces/{trace_id}/events."""

    trace_id: UUID
    seq: int
    kind: str
    payload: dict[str, Any]
    idempotency_key: str
    recorded_at: datetime


class TraceOut(BaseModel):
    """200 response for GET /traces/{trace_id}."""

    id: UUID
    policy_id: str
    policy_ver: int
    context_bundle_hash: str
    traceparent: str | None
    created_at: datetime
    event_count: int


class ReplayStepOut(BaseModel):
    """Single replay step (started/completed pair boundary)."""

    kind: str
    seq_from: int
    seq_to: int
    event_count: int


class ReplayOut(BaseModel):
    """200 response for GET /traces/{trace_id}/replay."""

    trace_id: UUID
    steps: list[ReplayStepOut]


class AuditOut(BaseModel):
    """200 response for GET /traces/{trace_id}/audit."""

    trace_id: UUID
    view_ver: int
    why: dict[str, Any]
    evidence: list[dict[str, Any]]
    facts_as_of: list[dict[str, Any]]
    writes: list[dict[str, Any]]
    as_of: datetime


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=TraceCreateOut,
    status_code=201,
    responses={201: {"description": "Trace created"}, **_RESPONSES},
)
def create_trace(
    body: TraceCreateIn,
    response: Response,
    traceparent_header: str | None = Header(
        default=None,
        alias="traceparent",
        max_length=128,
        pattern=_HEADER_SAFE_PATTERN,
    ),
    svc: TraceService = Depends(get_trace_service),
    session: Session = Depends(get_session),
) -> TraceCreateOut:
    """POST /traces – create a new decision trace (C4 §2).

    Requires policy_id, policy_ver, context_bundle_hash; traceparent optional (W3C propagation).
    Returns trace_id; use trace_id to append events.
    """
    traceparent = resolve_traceparent(
        body_traceparent=_sanitize_text(body.traceparent),
        header_traceparent=_sanitize_text(traceparent_header),
    )
    try:
        record = svc.create_trace(
            policy_id=_sanitize_required_text(body.policy_id, field_name="policy_id"),
            policy_ver=body.policy_ver,
            context_bundle_hash=_sanitize_required_text(
                body.context_bundle_hash,
                field_name="context_bundle_hash",
            ),
            traceparent=traceparent,
        )
        session.commit()
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    annotate_current_span(
        trace_id=record.id,
        policy_id=record.policy_id,
        policy_ver=record.policy_ver,
    )
    if record.traceparent:
        response.headers["traceparent"] = record.traceparent
    return TraceCreateOut(
        id=record.id,
        policy_id=record.policy_id,
        policy_ver=record.policy_ver,
        context_bundle_hash=record.context_bundle_hash,
        traceparent=record.traceparent,
        created_at=record.created_at,
    )


def _sanitize_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(sanitize_json(value))
    return cleaned or None


def _sanitize_required_text(value: str, *, field_name: str) -> str:
    cleaned = _sanitize_text(value)
    if cleaned is None:
        raise ValueError(f"{field_name} required")
    return cleaned


@router.post(
    "/{trace_id}/events",
    response_model=TraceEventOut,
    status_code=201,
    responses={201: {"description": "Event appended (idempotent)"}, **_RESPONSES},
)
def append_event(
    trace_id: UUID,
    body: TraceEventIn,
    svc: TraceService = Depends(get_trace_service),
    session: Session = Depends(get_session),
) -> TraceEventOut:
    """POST /traces/{trace_id}/events – append an event (idempotent via idempotency_key).

    Idempotency: same idempotency_key → same event returned, no duplicate inserted.
    seq is monotonically increasing within a trace.
    """
    annotate_current_span(trace_id=trace_id, trace_event_kind=body.kind)
    try:
        event = svc.append_event(
            trace_id=trace_id,
            kind=body.kind,
            payload=body.payload,
            idempotency_key=body.idempotency_key,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TraceEventOut(
        trace_id=event.trace_id,
        seq=event.seq,
        kind=event.kind,
        payload=event.payload,
        idempotency_key=event.idempotency_key,
        recorded_at=event.recorded_at,
    )


@router.get(
    "/{trace_id}",
    response_model=TraceOut,
    responses={200: {"description": "Trace materialized view"}, **_RESPONSES},
)
def get_trace(
    trace_id: UUID,
    svc: TraceService = Depends(get_trace_service),
) -> TraceOut:
    """GET /traces/{trace_id} – materialized trace view (state derived from events)."""
    annotate_current_span(trace_id=trace_id)
    try:
        record = svc.get_trace(trace_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    events = svc.list_events(trace_id)
    return TraceOut(
        id=record.id,
        policy_id=record.policy_id,
        policy_ver=record.policy_ver,
        context_bundle_hash=record.context_bundle_hash,
        traceparent=record.traceparent,
        created_at=record.created_at,
        event_count=len(events),
    )


@router.get(
    "/{trace_id}/replay",
    response_model=ReplayOut,
    responses={200: {"description": "Replay step graph"}, **_RESPONSES},
)
def get_replay(
    trace_id: UUID,
    svc: TraceService = Depends(get_trace_service),
) -> ReplayOut:
    """GET /traces/{trace_id}/replay – reconstruct exact step sequence from events."""
    annotate_current_span(trace_id=trace_id)
    try:
        steps = svc.get_replay(trace_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ReplayOut(
        trace_id=trace_id,
        steps=[
            ReplayStepOut(
                kind=s.kind,
                seq_from=s.seq_from,
                seq_to=s.seq_to,
                event_count=len(s.events),
            )
            for s in steps
        ],
    )


@router.get(
    "/{trace_id}/audit",
    response_model=AuditOut,
    responses={200: {"description": "Audit packet"}, **_RESPONSES},
)
def get_audit(
    trace_id: UUID,
    # str | None: avoids 422 when schemathesis sends literal "null" string for nullable date-time
    # (OpenAPI anyOf [{date-time}, {null}] causes schemathesis to generate "null" as query value)
    as_of: str | None = Query(None, description="Temporal slice for fact snapshot (ISO 8601)"),
    view_ver: int = Query(1, ge=1, description="Audit packet view version"),
    svc: TraceService = Depends(get_trace_service),
) -> AuditOut:
    """GET /traces/{trace_id}/audit – deterministic audit packet (cached, C4 §6)."""
    annotate_current_span(trace_id=trace_id, audit_view_ver=view_ver)
    # Parse as_of: treat absent/null/empty/invalid as None (schemathesis sends arbitrary strings)
    parsed_as_of: datetime | None = None
    if as_of and as_of.lower() != "null":
        try:
            parsed_as_of = datetime.fromisoformat(as_of)
        except ValueError:
            pass  # silently ignore invalid datetime: treat as None (no temporal filter)
    try:
        packet = svc.get_audit(trace_id, as_of=parsed_as_of, view_ver=view_ver)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return AuditOut(
        trace_id=packet.trace_id,
        view_ver=packet.view_ver,
        why=packet.why,
        evidence=packet.evidence,
        facts_as_of=packet.facts_as_of,
        writes=packet.writes,
        as_of=packet.as_of,
    )
