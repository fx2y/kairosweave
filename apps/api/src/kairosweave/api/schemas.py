from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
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
EmbeddingScalar = Annotated[float, Field(ge=-1.0, le=1.0, allow_inf_nan=False)]
EmbeddingVector = Annotated[list[EmbeddingScalar], Field(min_length=1536, max_length=1536)]


class Problem(BaseModel):
    """RFC 7807 error envelope – single contract for all 4xx/5xx."""

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None


class HealthzResponse(BaseModel):
    ok: bool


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
        if self.context != _SCHEMA_ORG_PREFIX:
            raise ValueError(f"@context must equal {_SCHEMA_ORG_PREFIX!r}")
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


# ---------------------------------------------------------------------------
# Bundle schemas: /context + /precedent ABI (N611/ST320/HC4/C3E3/C3E4)
# ---------------------------------------------------------------------------


class BundleEvidence(BaseModel):
    """Citation-backed evidence span (N614/TK310): content_id+span mandatory."""

    content_id: UUID
    span: dict[str, Any]
    strength: float = 1.0


class BundleNeighbor(BaseModel):
    """Struct-channel neighbor reference."""

    fact_id: UUID
    rel: str
    weight: float


class BundleItem(BaseModel):
    """Single ranked fact in a context bundle (N611/ST320)."""

    fact_id: UUID
    score: float
    channels: dict[str, float]  # debug=true => weighted contribution map: lex, sem, time, struct
    evidence: list[BundleEvidence] = Field(default_factory=list)
    neighbors: list[BundleNeighbor] = Field(default_factory=list)


class BundleOut(BaseModel):
    """Context bundle response (N611/HC4/C3E3).

    items: ranked facts with citation-only evidence.
    next_cursor: opaque pagination token; None when no more pages.
    debug: optional bundle-level diagnostics (weights, time-slice, semantic knobs).
    """

    items: list[BundleItem]
    next_cursor: str | None = None
    debug: dict[str, Any] | None = None


class BundleSpec(BaseModel):
    """Query spec for POST /context (N611/ST320/C3E3).

    q: free-text query.
    q_emb: optional 1536-dim embedding; enables semantic retrieval without server embedder.
    as_of: ISO-8601 timestamp; facts valid at this instant only.
    ef_search: optional per-request HNSW probe depth for semantic queries.
    k: max results; hard cap 50 (HC4).
    cursor: opaque pagination token from BundleOut.next_cursor.
    debug: emit per-item channel contributions + bundle diagnostics (C3V5).
    include_neighbors: whether to expand struct neighbors in each item.
    """

    q: str | None = None
    q_emb: EmbeddingVector | None = None
    as_of: datetime | None = None
    ef_search: int | None = Field(None, ge=1, le=1000)
    k: int = Field(20, ge=1, le=50)
    cursor: str | None = None
    debug: bool = False
    include_neighbors: bool = False


class PrecedentSpec(BaseModel):
    """Query spec for POST /precedent (N611/C3E4).

    One of fact_id, trace_id(source_run_id), q, or q_emb may be supplied;
    all-None returns empty bundle.
    time_decay_weight/edge_pref_weight: bias knobs layered on top of DEFAULT_WEIGHTS.

    ADR-NS (N-C0-NS): trace_id here means fact.source_run_id (run cohort grouping).
    It is NOT the Cycle-4 decision-trace identifier (that lives in the /traces API).
    Kept as-is for ABI stability; C4 introduces TraceRecord.id in the trace bounded context.
    """

    fact_id: UUID | None = None
    # source_run_id alias – NOT a C4 decision-trace id (see ADR-NS / N-C0-NS)
    trace_id: UUID | None = None
    q: str | None = None
    q_emb: EmbeddingVector | None = None
    as_of: datetime | None = None
    ef_search: int | None = Field(None, ge=1, le=1000)
    k: int = Field(20, ge=1, le=50)
    cursor: str | None = None
    debug: bool = False
    include_neighbors: bool = False
    time_decay_weight: float = Field(0.20, ge=0.0, le=1.0)
    edge_pref_weight: float = Field(0.20, ge=0.0, le=1.0)


# ---------------------------------------------------------------------------
# World-model schemas (Cycle-6)
# ---------------------------------------------------------------------------


class SnapshotBuildIn(BaseModel):
    as_of: datetime | None = None


class SnapshotBuildOut(BaseModel):
    snapshot_id: UUID
    as_of: datetime | None = None
    graph_hash: str
    node_count: int
    edge_count: int
    created: bool


class EmbeddingBuildIn(BaseModel):
    snapshot_id: UUID


class EmbeddingBuildOut(BaseModel):
    snapshot_id: UUID
    vector_count: int
    config_hash: str
    embedding_hash: str
    config: dict[str, Any]


class SimilarSpec(BaseModel):
    node_type: str = Field(pattern="^(trace|step|fact|entity)$")
    node_id: UUID
    snapshot_id: UUID | None = None
    as_of: datetime | None = None
    k: int = Field(10, ge=1, le=50)
    debug: bool = False


class SimilarItem(BaseModel):
    node_type: str
    node_id: UUID
    score: float
    channels: dict[str, float]
    weights: dict[str, float | str]


class SimilarOut(BaseModel):
    snapshot_id: UUID
    items: list[SimilarItem]
    planner: str


class PrecedentPersistIn(BaseModel):
    trace_id: UUID
    as_of: datetime | None = None
    snapshot_id: UUID | None = None
    k: int = Field(5, ge=1, le=20)


class PrecedentItem(BaseModel):
    ord: int
    node_type: str
    node_id: UUID
    score: float
    details: dict[str, Any]


class PrecedentOut(BaseModel):
    trace_id: UUID
    as_of: datetime
    snapshot_id: UUID
    items: list[PrecedentItem]


class OutcomeIn(BaseModel):
    trace_id: UUID
    metric: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]*\S[^\x00]*$")
    value: float = Field(allow_inf_nan=False)
    observed_at: datetime
    linked_fact_id: UUID | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class OutcomeOut(BaseModel):
    id: UUID
    trace_id: UUID
    metric: str
    value: float
    observed_at: datetime
    linked_fact_id: UUID | None
    meta: dict[str, Any]


class SimulateIn(BaseModel):
    trace_id: UUID
    metric: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]*\S[^\x00]*$")
    as_of: datetime | None = None
    snapshot_id: UUID | None = None
    k: int = Field(5, ge=1, le=20)


class SimulateOut(BaseModel):
    trace_id: UUID
    snapshot_id: UUID
    metric: str
    delta: float
    confidence: float
    based_on: list[UUID]
    assumptions: list[str]


class EvalRunIn(BaseModel):
    snapshot_id: UUID | None = None


class ScoreboardOut(BaseModel):
    snapshot_id: UUID
    evaluated_at: datetime
    case_count: int
    hit_at_10: float
    avg_lift: float
    payload: dict[str, Any]
