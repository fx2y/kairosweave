# ∇ KAIROSWEAVE: CORE MANDATES

## 0. METARULES
- **ULTRA-TERSE**: Density > verbosity. Assume expert reader.
- **ZERO DRIFT**: Code=Schema=Docs. CI fails on uncommitted/dirty.
- **APPEND-ONLY**: State is an event log. Merge=redirect. DO NOTHING on dup.

## 1. EXECUTION & SECRETS
- **100% MISE**: `mise run <task>` ONLY. Direct `uv/pnpm/pytest`=FATAL.
- **ZERO SECRETS**: No `.env`. `fnox exec` ONLY.
- **CI PARITY**: CI strictly runs `mise run verify`. No bespoke workflows.

## 2. ABI & CONTRACTS
- **SOT CONTRACT**: OpenAPI snapshot committed. Drift=FATAL.
- **FUZZ PROOF**: `schemathesis` enforces 100% compliance. 500=bug. 400/422/201 documented.
- **COMMITTED SDK**: `@kairosweave/sdk` output tracked. `sdk:drift` checks idempotence.

## 3. STATE & DATA
- **JSONB MANDATE**: Flexible schemas (`meta`, `props`, `span`) MUST be `JSONB`.
- **VECTOR/FTS**: `pgvector` HNSW (`<=>`), `pg_trgm` fuzzy, `websearch_to_tsquery`.
- **DB ISOLATION**: Temporal/MinIO/pgvector via `compose`. Ephemeral `testcontainers` for tests.

## 4. CODEX HIERARCHY
- `@.codex/rules/toolchain.md`: DAG, TS/Python limits.
- `@.codex/rules/backend.md`: API/Domain/Infra SoC, DB invariants.
- `@.codex/rules/testing.md`: Fuzzing, Determinism, Isolation.
