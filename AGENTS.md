# ∇ KAIROSWEAVE: CORE MANDATES
**0. METARULES**: ULTRA-TERSE. Density > verbosity. Assume expert reader. ZERO DRIFT (Code=Schema=Docs). APPEND-ONLY (State=event log, Merge=redirect). SQLite truth > narrative drift. Intent-first execution.
**1. EXECUTION**: 100% `mise run <task>`. Direct `uv/pnpm/pytest`=FATAL. ZERO SECRETS: `fnox exec` ONLY (no `.env`). CI parity = local `mise verify`.
**2. CONTRACTS**: OpenAPI=SoT. Snapshot drift=FATAL. Fuzz `schemathesis` (100% compliance, 500=bug, 400/422=spec'd). Tracked SDK output.
**3. INFRA/DATA**: `pgvector` pg18-trixie (port 5434), Official Temporal compose, MinIO. JSONB mandate for flex schemas. HNSW/pg_trgm.
**4. HIERARCHY**:
- `@.codex/rules/toolchain.md`: DAG, Speed, Static limits.
- `@.codex/rules/backend.md`: SoC, DB invariants, Routing.
- `@.codex/rules/testing.md`: Fuzzing, Testcontainers, Determinism.