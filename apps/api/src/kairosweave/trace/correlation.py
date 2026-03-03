from __future__ import annotations

from typing import Any

from opentelemetry import trace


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
        span.set_attribute(key, _coerce_attr(value))


def _coerce_attr(value: object) -> Any:
    if isinstance(value, bool | int | float | str):
        return value
    return str(value)
