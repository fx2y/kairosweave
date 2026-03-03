---
description: Architecture, pgvector, temporal
paths: ["src/**", "infra/**", "docker-compose*.yml"]
---
# BACKEND: SOC & INVARIANTS
**SOC STRICTNESS**: `src/api/` (Thin HTTP/I/O, no SA, 400/422 mapping, 500=FATAL) | `src/domain/` (Pure logic, clock, recursive sanitization) | `src/infra/` (SA repos, scoped sessions).
**DB/ALEMBIC**: `alembic/env.py` imports `kairosweave.infra.db` ONCE. Model `__table_args__` == Alembic `op.create_index`. Enums=`create_type=False`. Raw SQL for JSONB PK evidence.
**ROUTING**: Exact match > path params. Strict inputs (strip null bytes). Root `/healthz`/`/readyz` (503 on dep fail). Data strictly `/api/v1/`.
**FACT PLANE**: `content_id`=source_run_id (determinism). Dup ingest=200, no re-insert. PG14+ `CYCLE` recursive CTEs for acyclic supersession. Status derived via EXISTS, no in-place UPDATE.
**VECTOR**: `q_emb`=1536 floats [-1,1]. `SET LOCAL hnsw.ef_search` on query.