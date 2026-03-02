---
description: System architecture, Temporal compose, pgvector, fact plane
paths: ["src/**", "infra/**", "docker-compose*.yml"]
---
# ARCHITECTURE (PYTHON / FASTAPI)

- **SoC STRICTNESS**:
  - `src/api/`: Thin. HTTP I/O, validation. NEVER touch `SQLAlchemy`. Map exceptions to Problem schema (400/422). 500s=FATAL.
  - `src/domain/`: Pure logic, event clock. Zero DB/IO coupling. Recursive sanitization of null bytes/surrogates here.
  - `src/infra/`: IO & DB. `SQLAlchemy` repos. DB sessions strictly scoped.
- **DB MODELS & ALEMBIC**:
  - `infra/db/__init__.py` re-exports all models. `alembic/env.py` imports `kairosweave.infra.db` ONCE.
  - Model `__table_args__` MUST exactly match Alembic `op.create_index`.
  - Enums: `postgresql.ENUM(create_type=False)`.
  - JSONB Composite PKs: SA identity map crashes on dicts. Use raw SQL for JSONB PK evidence fetches/inserts.
- **ROUTING RULES**:
  - Exact match BEFORE path params.
  - Strict input validation (regex tokens). Strip null bytes (`\x00`) recursively from JSON payloads.
  - Root `/healthz` & `/readyz`. `readyz`=503 on dep failure. All data APIs strictly under `/api/v1/`.
- **FACT PLANE INVARIANTS**:
  - `content_id` is source_run_id for determinism. Duplicate ingest = return existing 200, no re-insert.
  - Acyclic supersession enforced via PG14+ `CYCLE` recursive CTEs. Checked post-edge-ingest.
  - `fact.status` is derived via EXISTS (superseded>contradicted>corroborated>stored); no in-place UPDATE.
  - Vector: `q_emb` is exactly 1536 finite floats [-1,1]. `ef_search` passed to `SET LOCAL hnsw.ef_search`.
