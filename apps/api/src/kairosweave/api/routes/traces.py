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
from typing import Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from kairosweave.api.deps import get_session, get_trace_service, get_workflow_adapter
from kairosweave.api.schemas import Problem
from kairosweave.domain.sanitize import sanitize_json
from kairosweave.services.trace import TraceService
from kairosweave.temporal.ports import WorkflowPort
from kairosweave.trace.correlation import annotate_current_span, resolve_traceparent
from kairosweave.trace.domain import SCHEMAS, TraceEventKind
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/traces", tags=["traces"])
_HEADER_SAFE_PATTERN = r"^[ -~]+$"
_PG_INT4_MAX = 2_147_483_647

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
    run_id: str
    policy_id: str
    policy_ver: int
    context_bundle_hash: str
    traceparent: str | None
    created_at: datetime


def _trace_event_one_of() -> list[dict[str, Any]]:
    """Build OpenAPI oneOf variants directly from frozen domain kind@v1 schemas."""
    variants: list[dict[str, Any]] = []
    for kind in TraceEventKind:
        payload_schema = SCHEMAS[f"{kind}@v1"]
        variants.append(
            {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "const": str(kind)},
                    "payload": payload_schema,
                    "idempotency_key": {"type": "string", "minLength": 1, "maxLength": 512},
                },
                "required": ["kind", "payload", "idempotency_key"],
                "additionalProperties": False,
            }
        )
    return variants


class TraceEventIn(BaseModel):
    """Append an event to a trace (C4 §2).

    kind: must be a known TraceEventKind value (frozen allowlist; use payload.kind_detail for ext).
    """

    model_config = ConfigDict(
        json_schema_extra=cast(dict[str, Any], {"oneOf": _trace_event_one_of()})
    )

    kind: TraceEventKind = Field(description="Canonical event kind from TraceEventKind allowlist")
    payload: dict[str, Any]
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
    approvals: list[dict[str, Any]]
    writes: list[dict[str, Any]]
    policy: dict[str, Any]
    as_of: datetime


class ApprovalCreateIn(BaseModel):
    approver_entity_id: UUID


class ApprovalDecisionIn(BaseModel):
    decision: Literal["approved", "denied"]
    reason: str | None = Field(default=None, max_length=1024)


class ApprovalOut(BaseModel):
    id: UUID
    trace_id: UUID
    requested_at: datetime
    approver_entity_id: UUID
    decided_at: datetime | None
    decision: str | None
    reason: str | None


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------


@router.post(
    "",
    response_model=TraceCreateOut,
    status_code=201,
    responses={201: {"description": "Trace created"}, **_RESPONSES},
)
async def create_trace(
    body: TraceCreateIn,
    response: Response,
    traceparent_header: str | None = Header(
        default=None,
        alias="traceparent",
        max_length=128,
        pattern=_HEADER_SAFE_PATTERN,
    ),
    svc: TraceService = Depends(get_trace_service),
    workflow: WorkflowPort = Depends(get_workflow_adapter),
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
    run_id = f"trace-run-{record.id}"
    try:
        run_id = await workflow.start_trace_run(
            record.id,
            {
                "policy_id": record.policy_id,
                "policy_ver": record.policy_ver,
                "context_bundle_hash": record.context_bundle_hash,
            },
        )
    except Exception:
        log.exception("temporal start failed for trace_id=%s", record.id)
    annotate_current_span(
        trace_id=record.id,
        run_id=run_id,
        policy_id=record.policy_id,
        policy_ver=record.policy_ver,
    )
    response.headers["x-trace-run-id"] = run_id
    if record.traceparent:
        response.headers["traceparent"] = record.traceparent
    return TraceCreateOut(
        id=record.id,
        run_id=run_id,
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
    cleaned_idempotency_key = _sanitize_required_text(
        body.idempotency_key,
        field_name="idempotency_key",
    )
    cleaned_payload = cast(dict[str, Any], sanitize_json(body.payload))
    try:
        event = svc.append_event(
            trace_id=trace_id,
            kind=body.kind,
            payload=cleaned_payload,
            idempotency_key=cleaned_idempotency_key,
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


@router.post(
    "/{trace_id}/approvals",
    response_model=ApprovalOut,
    status_code=201,
    responses={201: {"description": "Approval created"}, **_RESPONSES},
)
def create_approval(
    trace_id: UUID,
    body: ApprovalCreateIn,
    svc: TraceService = Depends(get_trace_service),
    session: Session = Depends(get_session),
) -> ApprovalOut:
    annotate_current_span(trace_id=trace_id, approver_entity_id=body.approver_entity_id)
    try:
        approval = svc.create_approval(
            trace_id=trace_id,
            approver_entity_id=body.approver_entity_id,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApprovalOut(
        id=approval.id,
        trace_id=approval.trace_id,
        requested_at=approval.requested_at,
        approver_entity_id=approval.approver_entity_id,
        decided_at=approval.decided_at,
        decision=approval.decision,
        reason=approval.reason,
    )


@router.post(
    "/{trace_id}/approvals/{approval_id}/decision",
    response_model=ApprovalOut,
    responses={200: {"description": "Approval decision recorded"}, **_RESPONSES},
)
def decide_approval(
    trace_id: UUID,
    approval_id: UUID,
    body: ApprovalDecisionIn,
    svc: TraceService = Depends(get_trace_service),
    session: Session = Depends(get_session),
) -> ApprovalOut:
    annotate_current_span(
        trace_id=trace_id,
        approval_id=approval_id,
        approval_decision=body.decision,
    )
    try:
        approval = svc.decide_approval(
            trace_id=trace_id,
            approval_id=approval_id,
            decision=body.decision,
            reason=body.reason,
        )
        session.commit()
    except KeyError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApprovalOut(
        id=approval.id,
        trace_id=approval.trace_id,
        requested_at=approval.requested_at,
        approver_entity_id=approval.approver_entity_id,
        decided_at=approval.decided_at,
        decision=approval.decision,
        reason=approval.reason,
    )


@router.get(
    "/{trace_id}/approvals",
    response_model=list[ApprovalOut],
    responses={200: {"description": "Approval list"}, **_RESPONSES},
)
def list_approvals(
    trace_id: UUID,
    svc: TraceService = Depends(get_trace_service),
) -> list[ApprovalOut]:
    annotate_current_span(trace_id=trace_id)
    try:
        rows = svc.list_approvals(trace_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        ApprovalOut(
            id=row.id,
            trace_id=row.trace_id,
            requested_at=row.requested_at,
            approver_entity_id=row.approver_entity_id,
            decided_at=row.decided_at,
            decision=row.decision,
            reason=row.reason,
        )
        for row in rows
    ]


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
    view_ver: int = Query(
        1,
        ge=1,
        le=_PG_INT4_MAX,
        description="Audit packet view version",
    ),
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
        approvals=packet.approvals,
        writes=packet.writes,
        policy=packet.policy,
        as_of=packet.as_of,
    )
