from __future__ import annotations

from uuid import UUID

from kairosweave.infra.db import SessionFactory, TraceRepository
from kairosweave.services.trace import TraceService
from kairosweave.temporal.types import EmitTraceEventInput


class ServiceTraceEventEmitter:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    def emit(self, request: EmitTraceEventInput) -> dict[str, object]:
        with self._session_factory() as session:
            repo = TraceRepository(session)
            event = TraceService(store=repo, audit=repo).append_event(
                trace_id=UUID(str(request.trace_id)),
                kind=request.kind,
                payload=request.payload,
                idempotency_key=request.idempotency_key,
            )
            session.commit()
        return {"seq": event.seq, "kind": event.kind}
