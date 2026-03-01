from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

STREAM_TOKEN_PATTERN = r"^[A-Za-z0-9._:-]+$"

# N411 / ST09: approved Schema.org @type values
ALLOWED_SCHEMA_ORG_TYPES: frozenset[str] = frozenset(
    {
        "Person",
        "Organization",
        "Place",
        "Product",
        "Event",
        "CreativeWork",
        "Article",
        "WebPage",
        "SoftwareApplication",
        "LocalBusiness",
    }
)
_SCHEMA_ORG_PREFIX = "https://schema.org"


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


# ---------------------------------------------------------------------------
# Entity schemas (N411 / ST09)
# ---------------------------------------------------------------------------


class EntityIn(BaseModel):
    """Schema.org-constrained entity create/resolve request (ST09)."""

    model_config = {"populate_by_name": True}

    context: str = Field(alias="@context")
    type: str = Field(alias="@type")
    props: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_schema_org(self) -> EntityIn:
        if not self.context.startswith(_SCHEMA_ORG_PREFIX):
            raise ValueError(f"@context must start with {_SCHEMA_ORG_PREFIX!r}")
        if self.type not in ALLOWED_SCHEMA_ORG_TYPES:
            raise ValueError(f"@type must be one of {sorted(ALLOWED_SCHEMA_ORG_TYPES)}")
        return self


class EntityCreateResponse(BaseModel):
    """Returned by POST /api/v1/entity; created=True on first creation."""

    id: UUID
    context: str
    type: str
    canonical_key: str | None
    props: dict[str, Any]
    created: bool
    created_at: datetime


class EntityOut(BaseModel):
    """Canonical entity response (GET /api/v1/entity/{id})."""

    model_config = {"from_attributes": True}

    id: UUID
    context: str
    type: str
    canonical_key: str | None
    props: dict[str, Any]
    created_at: datetime


class EntitySearchItem(BaseModel):
    entity_id: UUID
    alias: str
    score: float


class EntitySearchResponse(BaseModel):
    results: list[EntitySearchItem]
