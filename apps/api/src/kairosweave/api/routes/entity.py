"""Entity create/resolve/get/search routes (N431 + N432).

Redirect-aware GET: resolves redirect chain to canonical record.
Search: trigram similarity, score desc + entity_id asc tie-break (TK12).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from kairosweave.api.deps import get_entity_service, get_session
from kairosweave.api.routes._ids import parse_uuid_or_404
from kairosweave.api.schemas import (
    EntityCreateResponse,
    EntityIn,
    EntityOut,
    EntitySearchResponse,
)
from kairosweave.services.entity import EntityCommandService
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

router = APIRouter(prefix="/entity", tags=["entity"])


@router.post(
    "",
    responses={
        400: {"description": "Malformed JSON body"},
        200: {"description": "Entity already resolved – idempotent no-op"},
        201: {"description": "Entity created"},
        422: {"description": "Invalid Schema.org @context/@type"},
    },
)
def create_or_resolve_entity(
    entity_in: EntityIn,
    response: Response,
    service: EntityCommandService = Depends(get_entity_service),
    session: Session = Depends(get_session),
) -> EntityCreateResponse:
    """Create or resolve a Schema.org entity.

    Resolver pipeline (TK10): canonical-key exact → alias exact → trigram fuzzy → create.
    Returns 201 on creation, 200 on resolution; id is stable.
    """
    try:
        record, created = service.create_or_resolve(entity_in)
        session.commit()
    except HTTPException:
        session.rollback()
        raise
    except SQLAlchemyError as exc:
        session.rollback()
        log.exception("entity create_or_resolve rejected")
        raise HTTPException(status_code=422, detail="entity operation rejected") from exc
    except Exception:
        session.rollback()
        log.exception("entity create_or_resolve failed")
        raise

    response.status_code = 201 if created else 200
    return EntityCreateResponse(
        id=record.id,
        context=record.context,
        type=record.type,
        canonical_key=record.canonical_key,
        props=record.props,
        created=created,
        created_at=record.created_at,
    )


@router.get(
    "/search",
    response_model=EntitySearchResponse,
    responses={422: {"description": "Missing or empty query"}},
)
def search_entities(
    q: str = Query(min_length=1, description="Fuzzy alias search query"),
    service: EntityCommandService = Depends(get_entity_service),
) -> EntitySearchResponse:
    """Trigram similarity search over entity aliases.

    Returns score desc, entity_id asc for deterministic ordering (TK12).
    """
    # Strip null bytes (PostgreSQL TEXT rejects \x00); return empty for whitespace-only
    q_clean = q.replace("\x00", "")
    if not q_clean.strip():
        return EntitySearchResponse(results=[])
    results = service.search(q_clean)
    return EntitySearchResponse(results=results)


@router.get(
    "/{entity_id}",
    response_model=EntityOut,
    responses={404: {"description": "Entity not found or redirect target missing"}},
)
def get_entity(
    entity_id: str,
    service: EntityCommandService = Depends(get_entity_service),
) -> EntityOut:
    """Fetch canonical entity, following redirects (TK11)."""
    record = service.get_by_id(parse_uuid_or_404(entity_id, "entity not found"))
    if record is None:
        raise HTTPException(status_code=404, detail="entity not found")
    return EntityOut(
        id=record.id,
        context=record.context,
        type=record.type,
        canonical_key=record.canonical_key,
        props=record.props,
        created_at=record.created_at,
    )
