from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from kairosweave.api.deps import get_session, get_settings
from kairosweave.api.schemas import HealthResponse
from kairosweave.config import Settings
from kairosweave.infra.db import ping_database

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    return HealthResponse(ok=True, app_env=settings.app_env, db_ok=ping_database(session))
