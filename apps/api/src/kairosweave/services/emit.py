"""Shared append-only event emitter: canonical-json hash, single call per mutation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from hashlib import sha256

from kairosweave.domain.events import DomainEvent
from kairosweave.infra.db.repositories.events import EventRepository


def emit(
    kind: str,
    payload: dict,  # type: ignore[type-arg]
    refs: list[str],
    repo: EventRepository,
) -> None:
    """Append one immutable event receipt.

    Hash = sha256(kind|canonical_json(payload)) – deterministic dedup key.
    entity_refs stored in payload["_refs"] until events table gains FK col (CY1B).
    """
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    h = sha256(f"{kind}|{blob}".encode()).hexdigest()
    full: dict = {**payload, "_hash": h}
    if refs:
        full["_refs"] = refs
    repo.append(DomainEvent(stream=kind, kind=kind, payload=full, recorded_at=datetime.now(UTC)))
