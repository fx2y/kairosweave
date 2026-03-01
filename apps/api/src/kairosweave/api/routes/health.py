from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from kairosweave.api.deps import get_session, get_settings
from kairosweave.api.schemas import HealthzResponse, ReadyzResponse
from kairosweave.config import Settings
from kairosweave.infra.db import ping_database
from kairosweave.infra.storage import ping_minio
from sqlalchemy.orm import Session

router = APIRouter(tags=["system"])


@router.get("/healthz", response_model=HealthzResponse)
def healthz() -> HealthzResponse:
    """Liveness probe – no external deps."""
    return HealthzResponse(ok=True)


@router.get(
    "/readyz",
    response_model=ReadyzResponse,
    responses={503: {"description": "One or more dependencies not ready"}},
)
def readyz(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ReadyzResponse:
    """Readiness probe – checks DB and MinIO."""
    db_ok = ping_database(session)
    minio_ok = ping_minio(settings)
    ready = db_ok and minio_ok
    if not ready:
        raise HTTPException(status_code=503, detail="dependencies not ready")
    return ReadyzResponse(ready=ready, db_ok=db_ok, minio_ok=minio_ok)
