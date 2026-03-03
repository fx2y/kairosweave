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
        ctx = _PROPAGATOR.extract(request.headers)
        with _TRACER.start_as_current_span(request.url.path, context=ctx):
            response = await call_next(request)
        if "traceparent" in request.headers and "traceparent" not in response.headers:
            response.headers["traceparent"] = request.headers["traceparent"]
        return response

    return middleware
