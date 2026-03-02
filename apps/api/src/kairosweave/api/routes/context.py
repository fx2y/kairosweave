"""Context/Precedent query plane routes (N612/N613/HC4/C3E3/C3E4).

POST /context  → deterministic context bundle (BundleSpec → BundleOut).
POST /precedent → precedent primitive via same query core + bias (PrecedentSpec → BundleOut).

Reuse: route tx/error handling pattern from entity.py (D15/TK308).
Citation guard and cursor applied in ContextService (N614/N615).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from kairosweave.api.deps import get_context_service
from kairosweave.api.schemas import BundleOut, BundleSpec, PrecedentSpec
from kairosweave.services.context import ContextService
from sqlalchemy.exc import SQLAlchemyError

log = logging.getLogger(__name__)

router = APIRouter(prefix="/context", tags=["context"])


@router.post(
    "",
    response_model=BundleOut,
    responses={
        200: {"description": "Deterministic context bundle"},
        400: {"description": "Malformed request body"},
        422: {"description": "Invalid query spec"},
    },
)
def context_bundle(
    spec: BundleSpec,
    svc: ContextService = Depends(get_context_service),
) -> BundleOut:
    """POST /context – deterministic hybrid context bundle (HC4/C3E3).

    Returns ranked facts with citation-only evidence spans and optional
    channel score breakdown (debug=true). Supports cursor pagination (N615).
    """
    try:
        return svc.bundle(spec)
    except SQLAlchemyError as exc:
        log.exception("context bundle failed")
        raise HTTPException(status_code=422, detail="context query rejected") from exc
    except Exception:
        log.exception("context bundle unexpected error")
        raise


@router.post(
    "/precedent",
    response_model=BundleOut,
    responses={
        200: {"description": "Precedent bundle via query core"},
        400: {"description": "Malformed request body"},
        422: {"description": "Invalid precedent spec"},
    },
)
def precedent_bundle(
    spec: PrecedentSpec,
    svc: ContextService = Depends(get_context_service),
) -> BundleOut:
    """POST /context/precedent – precedent primitive on shared query core (C3E4).

    Accepts fact_id, trace_id(source_run_id), free q, or q_emb. Applies
    time_decay_weight and edge_pref_weight bias on DEFAULT_WEIGHTS.
    Returns same BundleOut shape.
    """
    try:
        return svc.precedent(spec)
    except SQLAlchemyError as exc:
        log.exception("precedent bundle failed")
        raise HTTPException(status_code=422, detail="precedent query rejected") from exc
    except Exception:
        log.exception("precedent bundle unexpected error")
        raise
