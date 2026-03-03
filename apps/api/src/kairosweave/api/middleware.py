from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_PROPAGATOR = TraceContextTextMapPropagator()
_TRACER = trace.get_tracer("kairosweave.api")

_Next = Callable[[Request], Awaitable[Response]]
_HTTP_MIDDLEWARE = Callable[[Request, _Next], Awaitable[Response]]


def traceparent_middleware() -> _HTTP_MIDDLEWARE:
    async def middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        inbound_traceparent = request.headers.get("traceparent")
        inbound_tracestate = request.headers.get("tracestate")
        ctx = _PROPAGATOR.extract(request.headers)
        with _TRACER.start_as_current_span(request.url.path, context=ctx):
            span = trace.get_current_span()
            if span is not None:
                if inbound_traceparent:
                    span.set_attribute("kairosweave.traceparent", inbound_traceparent)
                if inbound_tracestate:
                    span.set_attribute("kairosweave.tracestate", inbound_tracestate)
            response = await call_next(request)
        if inbound_traceparent or inbound_tracestate:
            _PROPAGATOR.inject(response.headers)
        if inbound_traceparent and "traceparent" not in response.headers:
            response.headers["traceparent"] = inbound_traceparent
        if inbound_tracestate and "tracestate" not in response.headers:
            response.headers["tracestate"] = inbound_tracestate
        return response

    return middleware
