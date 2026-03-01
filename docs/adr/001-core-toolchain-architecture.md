# ADR 001: Core Toolchain, Orchestration & Architecture

**Date**: 2026-03-01
**Status**: Accepted

## Context & Mandate
Strict determinism, CI/local parity, sub-second verify cycles. Banned: ad-hoc CLI paths (`uv`, `npm`), `.env` workflows, flaky test fixtures. Required: Full subsumption of dev-loop by `mise`+`fnox`, contract-driven API testing, zero-config onboarding.

---

## 1. Orchestration & Execution: `mise` DAG
**Decision**: `mise` is the sole execution control-plane.
**Constraint**: CI and local dev share the exact same entrypoint: `mise run up && mise run verify`.

### Mechanism
- **Task DAG**: `verify` first wave: `fmt, lint, type, unit, db-migrate-check, pre-commit, sdk:check, sdk:drift`; second wave: `smoke, openapi:check, api-contract, e2e-smoke`.
- **Caching**: `sources`/`outputs` stamps enable incremental/zero-time skips.
- **Preflight**: `mise run doctor` validates docker daemon, symlinks `fnox`/`watchexec` to `~/.local/bin` to unblock non-interactive shells.

```toml
# snippet: mise.toml verify DAG (CY1C)
[tasks.verify]
run = [
  { tasks = ["fmt", "lint", "type", "unit", "db-migrate-check", "pre-commit", "sdk:check", "sdk:drift"] },
  { tasks = ["smoke", "openapi:check", "api-contract", "e2e-smoke"] },
]
```

## 2. Secrets Management: `fnox` Only
**Decision**: `.env` files are explicitly banned.
**Constraint**: `fnox` is the sole authorized secret injector via local/profiles.

### Mechanism
All tasks run wrapped. `mise` commands execute under `fnox exec -- ...` ensuring secrets surface identically locally and in CI without disk persistence.

## 3. Toolchain Fast-Paths
**Decision**: Best-in-class Rust-based tooling for max speed.
- **Python**: `uv` (deps/sync) + `ruff` (fmt/lint) + `pyright` (types, scoped to `src` only to reduce test-infra churn).
- **TypeScript**: `pnpm` + `biome`.

## 4. Local Infrastructure & Topology
**Decision**: Bound local infra to official Docker Compose images, with strict port overrides to prevent host collisions.
- **DB (App)**: `pgvector` pg18-trixie @ `5434` (volume: `/var/lib/postgresql`).
- **Temporal**: Vendored official compose. UI @ `8088`, Temporal DB @ `5433`.
- **Blob**: MinIO (standard).

```mermaid
graph TD;
    Developer-->|mise run up|Doctor(doctor.sh preflight);
    Doctor-->Compose(Docker Compose);
    Compose-->AppDB[pgvector:5434];
    Compose-->Temporal[Temporal Server
UI:8088];
```

## 5. Domain Architecture
**Decision**: Strict API / Domain / Infra split (SoC).
- **API**: FastAPI (thin routes). Maps runtime failures (SQL exceptions) to 422, un-parsable to 400.
- **Domain**: Pure logic, event clock.
- **Infra**: SQLAlchemy repositories.

## 6. Testing Determinism & Concurrency
**Decision**: Absolute isolation for test robustness and DAG parallelism.
- **DB Isolation**: `testcontainers` pgvector (per-session) + per-test SQLAlchemy transaction rollback + event-seed fixtures. Order-agnostic.
- **Port Partitioning**: Integration scripts (`with_api.sh`) dynamically partition `API_PORT` (8001..8005) to avoid EADDRINUSE during concurrent DAG runs.

## 7. Contract-Driven Verification
**Decision**: OpenAPI schema is the source of truth.
- **Guard 1**: OpenAPI snapshot committed to repo. Any drift during `verify` is fatal.
- **Guard 2**: `schemathesis` fuzzes the local application via the committed snapshot. Real 500s are caught and fixed (e.g., token stream validation).

### Workflow Example: Modifying the API
1. Modify FastAPI route.
2. Run `mise run verify` -> **FAILS** (OpenAPI snapshot drift).
3. Run `mise run openapi:gen` to accept new schema.
4. Run `mise run sdk:gen` to regenerate TypeScript SDK; commit updated `packages/sdk/src/`.
5. Run `mise run verify` -> `schemathesis` fuzzes new endpoints -> **PASS**.
