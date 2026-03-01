# ADR 002: Immutable Evidence & Contract-First Entity Resolution

## 1. Context & Mandates
Systemizes learnings from `spec-0` databases (`00-learnings`, `02-htn`, `02-tasks`, `02-tutorial`). 
**Core Doctrine:** Deterministic artifacts, immutable evidence, `mise`-only execution, zero manual toolchains, pure-function extraction.

## 2. Constraints & Decisions (The Law)
- **Execution (C1-C8, D1-D11):** `fnox` secret injection only. Zero ad-hoc `uv`/`pnpm`/`pytest` paths. Fast-path: `uv`+`ruff`, `pnpm`+`biome`.
- **Topology (C9, D12):** Strict mono-root (`apps/api/**`, `apps/web/**`, `packages/sdk/**`). Root scripts deleted. 
- **Contracts (C4-C5, D7-D8):** OpenAPI is SoT. Live runtime mapped exactly via Schemathesis fuzzing. Drift is fatal. 
- **DB Spine (C11, D16-D18):** `pg18-trixie` + `pgvector` + `pg_trgm`. JSONB for payloads (`content.meta`, `entity.props`), typed columns for query keys. Alembic conventions locked. Op.execute invisible to autogen; explicit `create_index` mandatory.

## 3. Architecture Deep-Dive

### A. Immutable Content Ingest (CY1A)
- **Idempotency:** SHA-256 identity. `ON CONFLICT DO NOTHING` + CTE fetch.
- **Rule (TK07-TK09):** Hash is identity. Immutability > convenience. Never PATCH/DELETE content. 
- **Receipts:** Every mutation -> append-only event (`DomainEvent` + hash).

**ST07: Idempotent content upsert**
```sql
INSERT INTO content(sha256, media_type, bytes, s3_key, source, uri, meta) VALUES ($1,$2,$3,$4,$5,$6,$7)
ON CONFLICT (sha256) DO UPDATE SET meta = content.meta || EXCLUDED.meta RETURNING id;
```

### B. Entity Resolution & Merging (CY1B)
- **Model:** `Schema.org` constrained (`@context`, `@type`). 
- **Resolver (TK10):** Deterministic exact match (`canonical_key`) outranks fuzzy fallback (`pg_trgm` score). 
- **Merge (TK11):** Merge is redirect, not delete. 

**ST12: Merge as redirect**
```python
db.execute("INSERT INTO entity_redirect(from_id,to_id) VALUES($1,$2) ON CONFLICT DO NOTHING", from_id, to_id)
emit("entity.merged", {"from": str(from_id), "to": str(to_id)}, [str(from_id), str(to_id)])
```

**ST11: Trigram search (Deterministic tie-break: TK12)**
```sql
SELECT entity_id, alias, similarity(alias, $1) AS score FROM entity_alias WHERE alias % $1 ORDER BY score DESC, entity_id ASC LIMIT 20;
```

### C. Mention Extraction (CY1C)
- **Pipeline (TK13):** Extraction baseline MUST be pure function (regex). LLM semantic extraction is composable adapter.
- **Persistence (ST14):** `ON CONFLICT DO NOTHING` upsert on `(content_id, entity_id, span_start, span_end)`.

## 4. Workflows & Validation (HTN/Tasks)
Executed via strict cycles (WIP limited):
- **CY0A:** ABI Shell Lock (`/api/v1`, `Problem` schema ST03, cached OpenAPI ST02).
- **CY0B:** DB Spine & Tooling (Alembic names ST05, pre-commit, SDK scaffold).
- **CY1A/1B/1C:** Feature Verticals + Verification.

**Validation Doctrine:**
- **Schemathesis:** Excludes `negative_data_rejection` for multipart. Null-byte sanitized recursively. Tests validate HTTP links.
- **SDK Drift:** Hash idempotence check on dirty feature trees. Generated via `typescript-fetch` ST15.
- **Live Smoke:** `web:smoke` runs Next build + live page boot proving SDK-backed calls over network (I027, C26).

## 5. Developer Experience (Tutorial Tracks)
Tracks: `TRK-PO` (Proof), `TRK-QA` (Gate), `TRK-FDE` (Drill). Modules (M00-M09):
1. **M00 Operator Law:** `fnox exec -- mise run` only.
2. **M01 Bootstrap Spine:** `doctor` -> `up` -> `db:migrate` -> `db:seed`.
3. **M03 ABI Lock:** `openapi:check` -> `api-contract` (Schemathesis).
4. **M07 Full Gate:** `verify --force` -> cache prove rerun (`M07.2`). Warm runs must skip via dependency stamps (I029).
