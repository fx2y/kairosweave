---
description: System architecture, Temporal compose, pgvector
paths: ["src/**", "infra/**", "docker-compose*.yml"]
---
# ARCHITECTURE (PYTHON / FASTAPI)

- **SoC STRICTNESS**:
  - `src/api/`: FASTAPI. Thin. HTTP translation, I/O validation. NEVER touch `SQLAlchemy` directly (use Depends injected Services). Maps exceptions to 400/422 (Problem schema). `500`s = FATAL.
  - `src/domain/`: PURE LOGIC. Event clock. Pure fns (e.g., `RegexExtractor`). 
  - `src/infra/`: IO & DB. `SQLAlchemy` repos.
- **DB MODELS**: 
  - `infra/db/__init__.py` re-exports all models.
  - `alembic/env.py` imports `kairosweave.infra.db` ONCE to avoid `Table already defined` errors.
- **DB SCHEMA**:
  - JSONB > JSON. 
  - Model `__table_args__` indices MUST match Alembic `op.create_index` (no raw `op.execute` for indices).
- **ROUTING RULES**:
  - Exact match (`/search`) BEFORE path params (`/{id}`).
  - Endpoints validate inputs strictly (e.g., regex-scheme token checks). Strip null bytes (`\x00`) recursively from JSON payloads.
  - `healthz` / `readyz` are root-level (k8s standard). `readyz` emits explicit 503 on dependency failure.