from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

STREAM_TOKEN_PATTERN = r"^[A-Za-z0-9._:-]+$"


class HealthResponse(BaseModel):
    ok: bool
    app_env: str
    db_ok: bool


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
