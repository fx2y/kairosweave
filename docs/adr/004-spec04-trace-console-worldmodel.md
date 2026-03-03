# ADR 004: Spec-04 Trace Ledger, Expert Console & World Model

## 1. Thesis & Hard Laws
**Goal**: Ship Spec-04 end-to-end. Establish an immutable decision trace ledger, a high-density expert UI, and a deterministic world-model simulation loop.

**Hard Laws**:
- **Tooling Doctrine**: `mise`-only orchestration. Fast-path: `uv`+`ruff` (Python), `pnpm`+`biome` (TS). Zero ad-hoc shell paths.
- **Topology**: Mono-root API under `apps/api/src/kairosweave`. Deep boundaries via Ports/Fakes (`trace/`, `temporal/`, `worldmodel/`). Service layers never touch raw DB sessions (`session` leakage forbidden).
- **Contracts SoT**: OpenAPI dictates reality. Generated SDK (`packages/sdk/src`) is committed. Drift checks (`sdk:drift`, `openapi:check`) are fatal CI blockers. `400/422/201` mapped strictly.
- **State Mutation**: Strictly append-only. `UPDATE` is banned for trace events and fact status. Derived views project state dynamically.

## 2. Decision Trace Ledger (Cycle 4)
The immutable System of Record (SOR) for execution context, approvals, and outcomes.

### Architecture & Boundaries
- **Inversion of Control**: FastAPI routes inject `TraceService` which depends purely on `TraceStorePort` (Protocol). Enables fast DB-free tests.
- **Route Shell**: Routes exclusively handle HTTP layer translation and atomic commit/rollback.

```python
# SN-T403: Route Shell - Strict SoC
@router.post("/traces/{trace_id}/events")
def append_trace_event(...):
    try:
        out = svc.append_event(...) # Service: Pure orchestration
        session.commit()            # Route: TX Boundary
        return out
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(status_code=422, detail="trace event rejected") from exc
```

### Data Layer
- DB-driven monotonic `seq` allocation prevents ORM race conditions. Idempotency guarantees duplicate append attempts `DO NOTHING` without exploding.

```sql
-- SN-T401: Stable, lock-free seq increment
INSERT INTO trace_event(trace_id,seq,kind,idempotency_key,payload)
SELECT :tid, COALESCE(MAX(seq),0)+1, :kind, :ikey, CAST(:payload AS jsonb)
FROM trace_event WHERE trace_id=:tid
ON CONFLICT(trace_id,idempotency_key) DO NOTHING;
```

### Correlation & Temporal
- **W3C `traceparent`**: Native OTel parsing in FastAPI middleware. Header continuity strictly maintained.
- **Temporal Workflow**: Time/randomness mocked strictly. Deterministic workflow replays enforced via `temporal:replay-test`. Branching must use version guards (`patched/get_version`).

## 3. Expert Console (Cycle 5)
High-density, low-latency operator interface with deterministic behavior rendering.

### Architecture
- **Data Hook Layer**: Strong separation of transport. Uses React Query over Zod-validated SDK client bounds.

```typescript
// SN-T501: Data Layer wrapper
export function useTrace(id: string){
  return useQuery({
    queryKey: ["trace", id],
    queryFn: async () => TraceOutSchema.parse(await api.getTrace({id}))
  })
}
```

### Rendering & UX
- **Virtualized Tables**: `TanStack Virtual` handles 50k+ row arrays, keeping DOM shallow and rendering snappy. Stable `id`s block hydration drift.
- **Replay Bounds**: URL routing encodes exact `seq` bounds (`?tab=replay&from=S&to=E`). Back-end groups `started`/`completed` payloads.
- **Keyboard-first Ops**: Global Cmd+K palette. Zero reliance on mouse traversal. e2e tests lock Playwright locators to `role/name` constraints.

## 4. World Model Loop (Cycle 6)
Queryable precedent retrieval, counterfactual simulation, and continuous offline evaluations.

### Structural Embeddings
- **Snapshot Isolation**: Embeddings are rigidly scoped to an immutable `snapshot_id`. Mixing spaces across graphs invalidates semantics.
- **HNSW Vectors**: High-speed retrieval of deterministic `node2vec` walks. Config+seed must be persistently pinned to embeddings.

```sql
-- SN-T601: node_embed DDL
CREATE TABLE node_embed(
  node_type text NOT NULL, node_id uuid NOT NULL, snapshot_id uuid NOT NULL,
  emb vector(128) NOT NULL,
  PRIMARY KEY(node_type,node_id,snapshot_id)
);
CREATE INDEX node_embed_hnsw ON node_embed USING hnsw (emb vector_l2_ops);
```

### Similarity & Simulation
- **Hybrid Retrieval Primitive**: Transparent multi-modal blending. No opaque magic numbers.

```python
# SN-T604: Hybrid Similarity Blend
score = w_struct*struct + w_sem*sem + w_time*time + w_policy*policy
return sorted(rows, key=lambda r: (-r.score, -r.upper_ts, r.id))[:k]
```

- **Eval Hit@K**: Precedent selection evaluated securely against derived outcomes `hit = int(any(p in recomputed[:10] for p in chosen[:3]))`.

## 5. Closure & Operations (Cycle 7 & Tutorials)
- **Verify DAG (`M07`)**: The sole measure of truth. `lint -> type -> unit -> db-migrate-check -> sdk:drift -> web:build -> api-contract`. If verify fails, the branch is poisoned.
- **Contract Fuzzing**: `schemathesis` guarantees `positive_data_acceptance`. Null byte sanitization occurs recursively. API must degrade gracefully (`400/422`), never `500`.
- **Operator Read-Path**: Tutorials dynamically read SQLite to bypass stale documentation (`ST002 Load Shipped Truth`).
