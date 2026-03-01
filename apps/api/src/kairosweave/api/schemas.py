from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

STREAM_TOKEN_PATTERN = r"^[A-Za-z0-9._:-]+$"


class Problem(BaseModel):
    """RFC 7807 error envelope – single contract for all 4xx/5xx."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None


class HealthResponse(BaseModel):
    ok: bool
    app_env: str
    db_ok: bool


class ReadyzResponse(BaseModel):
    ready: bool
    db_ok: bool
    minio_ok: bool


class EventCreate(BaseModel):
    stream: str = Field(min_length=1, max_length=128, pattern=STREAM_TOKEN_PATTERN)
    kind: str = Field(min_length=1, max_length=128, pattern=STREAM_TOKEN_PATTERN)
    payload: dict[str, Any]


class EventView(BaseModel):
    model_config = {"from_attributes": True}

    id: int
    stream: str
    kind: str
    payload: dict[str, Any]
    recorded_at: datetime


class ClockResponse(BaseModel):
    now: datetime
    source: str


class ContentIngestResponse(BaseModel):
    """Returned by POST /api/v1/content; created=True on first ingest."""

    id: UUID
    sha256: str
    created: bool


class ContentResponse(BaseModel):
    """Returned by GET /api/v1/content/{id}."""

    model_config = {"from_attributes": True}

    id: UUID
    sha256: str
    media_type: str
    bytes: int
    url: str
    source: str | None
    uri: str | None
    meta: dict[str, Any]
    created_at: datetime
