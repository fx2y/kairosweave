from __future__ import annotations

from typing import Any

from opentelemetry import trace

_ATTR_MAP = {
    "trace_id": "kairosweave.trace_id",
    "run_id": "kairosweave.run_id",
    "policy_id": "kairosweave.policy_id",
    "policy_ver": "kairosweave.policy_ver",
    "trace_event_kind": "kairosweave.trace_event_kind",
    "audit_view_ver": "kairosweave.audit_view_ver",
    "approval_id": "kairosweave.approval_id",
    "approval_decision": "kairosweave.approval_decision",
    "approver_entity_id": "kairosweave.approver_entity_id",
}


def resolve_traceparent(
    *,
    body_traceparent: str | None,
    header_traceparent: str | None,
) -> str | None:
    return body_traceparent or header_traceparent


def annotate_current_span(**attrs: object) -> None:
    span = trace.get_current_span()
    if span is None:
        return
    for key, value in attrs.items():
        if value is None:
            continue
        span.set_attribute(_ATTR_MAP.get(key, key), _coerce_attr(value))


def _coerce_attr(value: object) -> Any:
    if isinstance(value, bool | int | float | str):
        return value
    return str(value)
