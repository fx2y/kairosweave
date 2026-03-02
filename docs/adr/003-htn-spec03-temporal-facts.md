# 003: HTN-Driven Temporal Fact Plane & Architecture (Spec-03)

**Status:** Accepted
**Date:** 2026-03-02
**Drivers:** Spec-0 HTN SQLite (`03-htn`, `03-tasks`, `00-learnings`, `03-tutorial`)

## 1. Context & Tenets

Spec-03 introduces a temporal fact plane, hybrid retrieval core, and an immutable resolution graph. System complexity demands ultra-rigid, machine-verifiable execution governed by a Hierarchical Task Network (HTN).

**Core Dogma (from `00-learnings.sqlite`):**
*   **Orchestration Strictness:** `mise` is the sole control plane. No ad-hoc `npm/uv/pytest` execution. [C2, D1]
*   **Zero Secrets:** `fnox` is the only secret injector. `.env` workflows are banned. [C1, D2]
*   **Fast Paths Only:** Python via `uv` + `ruff`. TS via `pnpm` + `biome`. [C3]
*   **Contract Sovereignty:** OpenAPI snapshot is the absolute Source of Truth (SoT). Drift is fatal. `schemathesis` enforces ABI fuzzing against the live app. SDK artifacts (`packages/sdk/src`) are generated, committed, and drift-checked in CI. [C4, C5, C12, C19, D7]
*   **Topology:** Mono-root backend at `apps/api/src/kairosweave`. Clean API / Domain / Infra boundary. [C9, D5, D12]
*   **Persistence:** Postgres 18 `pgvector`. `JSONB` mandatory for payload cols (Content/Entity) to enable `GIN` indexing. [C11, C18, D3]

## 2. HTN Execution Topology (Spec-03)

The delivery pipeline is hard-gated by 5 HTN Cycles, demanding deterministic progression.

### Delivery Graph
```mermaid
graph TD;
    CY2A[CY2A: Fact DDL + Temporal Base] --> CY2B[CY2B: Fact Extraction + Idempotent Write];
    CY2B --> CY2C[CY2C: Resolution Graph + Synthesis];
    CY2C --> CY3A[CY3A: Hybrid Retrieval Core];
    CY3A --> CY3B[CY3B: Query ABI + Precedent];
```

*   **CY2A (Temporal Base):** Stand up fact-plane schema/ORM/repo seams with strict PG primitives (`fact_asof`, `fact_current` views, GiST+GIN). [T211-T223]
*   **CY2B (Extraction):** Strict-JSON pipeline `content -> fact`. Atomic transactions + deterministic hash idempotency. [T311-T314]
*   **CY2C (Resolution):** Candidate/judge graph and synthesized facts. Invariants for `done2`.
*   **CY3A (Retrieval):** Implement lex + sem + time + struct retrieval with explicit weighted scoring.
*   **CY3B (ABI):** Ship `/context` and `/precedent`. Contract, runtime, SDK, Web proofs.

## 3. Architecture & Patterns

### 3.1 Domain/Infra Seams (D15, D16)
Routes must NOT interact with SQLAlchemy directly. Inject both Service and Session via `Depends()`. FastAPI caches the session per request lifecycle.

```python
# API Layer (apps/api/src/kairosweave/api/v1/facts.py)
@router.post("/", response_model=FactResponse, status_code=201)
def create_fact(
    payload: FactCreate,
    service: FactService = Depends(get_fact_service) # Injects session internally
):
    return service.ingest(payload)
```

### 3.2 Idempotency & Determinism (CY2B, D6)
Writes (especially extraction) must be functionally pure and atomic. Use deterministic hashing.
*   **Tests:** Use `testcontainers` pgvector. Require per-test transaction rollback + event-seed fixtures to enforce event clock alignment.

```python
# Domain Logic
def generate_fact_hash(content_id: UUID, raw_extraction: dict) -> str:
    # Deterministic JSON serialization
    canon = json.dumps(raw_extraction, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(f"{content_id}:{canon}".encode()).hexdigest()

# Repository layer (ON CONFLICT DO NOTHING)
stmt = insert(FactRecord).values(**data).on_conflict_do_nothing(index_elements=['content_id', 'fact_hash'])
```

### 3.3 Schema & Index Parity (C18, D18)
`GIN` index declarations must exist in **both** the SQLAlchemy model and the Alembic migration.

```python
# Model
class FactRecord(Base):
    __tablename__ = "fact_core"
    payload = Column(JSONB, nullable=False)
    __table_args__ = (
        Index('ix_fact_payload_gin', 'payload', postgresql_using='gin'),
    )

# Migration (op.execute required for complex PG trgm/gin setup)
def upgrade():
    op.execute("CREATE INDEX ix_fact_payload_gin ON fact_core USING GIN (payload)")
```

### 3.4 API Exceptions & Contracts (D8, D13)
All exceptions must map to RFC 7807 Problem Details schemas. No raw `HTTPValidationError`. 422 schemas must explicitly reference the `Problem` schema in OpenAPI to appease `schemathesis`.

## 4. Live Validation Tracks

Spec-03 explicitly rejects mocks in validation. Value is proven via 3 Persona Tracks targeting live local infrastructure.

1.  **TRK-PO (Product Owner):** Demonstrate live `/context` and `/precedent` value in <= 30m. Zero mocks.
2.  **TRK-QA (Quality Assurance):** Prove contractual/runtime truth and expose red gates with deterministic evidence.
3.  **TRK-FDE (Forward Deployed Engineer):** Operate, diagnose, and handoff a live stack (`mise run doctor`, fnox envs, temporal UI).

**Track Execution Protocol:**
All tracks execute through a sequence of Modules (`M00`->`M04`) defining entry/exit gates, validating the live system state against expected signal outputs via `mise` task runners.
