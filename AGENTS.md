# ∇ KAIROSWEAVE: CORE MANDATES (v2)

## 0. METARULES
- **ULTRA-TERSE**: No boilerplate. Density > verbosity.
- **ZERO DRIFT**: Code = Schema = Docs. CI fails if anything is uncommitted/dirty.

## 1. EXECUTION & SECRETS
- **100% MISE**: `mise run <task>` ONLY. Direct `uv/pnpm/pytest` = FATAL.
- **0 SECRETS**: NO `.env`. `fnox` ONLY. Secret blast radius contained to `fnox exec -- mise run <task>`.
- **CI PARITY**: CI strictly runs `mise run verify`. No bespoke workflows.

## 2. ABI & CONTRACTS
- **CONTRACT = SOT**: OpenAPI snapshot committed. CI drift = FATAL.
- **FUZZ PROOF**: `schemathesis` enforces 100% contract compliance. 500s are bugs. 400/422/201 must be explicitly documented.
- **SDK COMMITTED**: `@kairosweave/sdk` output is version-controlled. `sdk:drift` checks hash idempotence.

## 3. STATE & DATA
- **APPEND-ONLY**: Event clock center. Merge = redirect, no deletion. Duplicate ingest = `ON CONFLICT DO NOTHING`.
- **JSONB MANDATE**: All flexible schemas (`meta`, `props`, `payload`) MUST use `JSONB` to enable `pgvector` and GIN indices.
- **INFRA ISOLATION**: `pgvector`, MinIO, Temporal via `docker compose`. Ephemeral `testcontainers` for tests.

## 4. CODEX HIERARCHY
- `@.codex/rules/toolchain.md` (DAG, Formatting, TS/Python)
- `@.codex/rules/backend.md` (Architecture, API/Domain/Infra SoC)
- `@.codex/rules/testing.md` (Isolation, Fuzzing, Determinism)
