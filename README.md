# Kairosweave

Immutable decision-trace ledger and temporal world-model harness built on Postgres 18 (`pgvector` + `pg_trgm`), Temporal deterministic workflows, MinIO content-addressed storage, OpenAPI-as-Source-of-Truth with a generated TypeScript SDK, and Schemathesis stateful contract fuzzing.

## Architecture

`kairosweave` models decision provenance and temporal world state as append-only, replayable, contract-verified subsystems:

- **Immutable Decision-Trace Ledger**: Append-only `trace` and `trace_event` records capture execution context bundles, policy evaluations, approvals, and outcomes with W3C `traceparent` correlation. Service orchestration (`TraceService`) is decoupled from storage via port protocols (`TraceStorePort`), keeping domain logic testable without a database.
- **Temporal-Fact World Model**: Tracks entities, mentions, and bi-temporal facts with valid-time / transaction-time semantics, canonical fact hashing, deterministic entity resolution, hybrid lexical + vector retrieval (`pg_trgm` + `pgvector`), and graph/embedding simulation (`worldmodel`).
- **Content & Mention Pipeline**: Content ingestion hashes payloads by `sha256` with idempotent upserts (`ON CONFLICT DO NOTHING`) into Postgres and immutable blob storage in MinIO. Deterministic extractors map mentions (emails to `Person`, URLs to `Organization`) with span-uniqueness guards and a composable `ExtractorProtocol` for optional LLM adapters.
- **Durable Workflow Replay (Temporal)**: Decision trace workflows (`TraceRunWorkflow`) run on Temporal with explicit patch gates and automated `Replayer` determinism verification in the unit test suite.
- **OpenAPI as Source of Truth & Generated SDK**: The FastAPI schema is frozen as a committed snapshot at [`packages/contracts/openapi.json`](packages/contracts/openapi.json). The TypeScript fetch client in [`packages/sdk/src/`](packages/sdk/src/) is generated directly from that snapshot, drift-checked for idempotency, and consumed by the Next.js console (`apps/web`) via `transpilePackages`.
- **Stateful Contract Fuzzing (Schemathesis)**: Live API endpoints are property-fuzzed against `packages/contracts/openapi.json` via Schemathesis, validating strict RFC 7807 `Problem` error shapes and response schemas.

## Repository Layout

```text
kairosweave/
├── apps/
│   ├── api/                # FastAPI service, Alembic migrations, domain/trace/worldmodel/temporal modules & tests
│   └── web/                # Next.js 15 trace replay, audit, facts & scoreboard console (+ Playwright e2e)
├── packages/
│   ├── contracts/          # Committed OpenAPI 3.1 snapshot (openapi.json)
│   └── sdk/                # Generated TypeScript fetch SDK (@kairosweave/sdk)
├── infra/
│   ├── compose/            # Postgres 18 (pgvector) + MinIO compose stack
│   └── temporal/           # Vendored Temporal server compose stack
├── docs/adr/               # Architecture Decision Records (ADRs 001–004)
├── .mise.toml              # Declarative local/CI task DAG with source/output caching
└── fnox.toml               # Secret & runtime config resolution (no .env files)
```

## Quickstart

### Prerequisites

- [mise](https://mise.jdx.dev/) (provisions Python 3.12, `uv`, Node 22, `pnpm`, `fnox`, `watchexec`)
- Docker / Docker Compose (for full Postgres 18 + `pgvector`, MinIO, and Temporal integration flows)

### Fast Offline Checks (No Docker Required)

```bash
# Python lint, format check, static types, and unit + Temporal replay tests
uv sync --group dev --frozen
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q apps/api/tests/unit

# TypeScript SDK & Next.js console lint, typecheck, and build
pnpm install
pnpm -C packages/sdk exec biome check src
pnpm -C packages/sdk run check
pnpm -C apps/web exec biome check .
pnpm -C apps/web exec tsc --noEmit
pnpm -C apps/web exec next build
```

### Full Local Stack (`mise`)

```bash
mise install
mise run doctor
mise run up
mise run db:migrate
mise run db:seed
mise run verify
```

`mise run up` provisions:
- **Postgres 18 + `pgvector`** (`pgvector/pgvector:pg18-trixie`)
- **MinIO** (S3-compatible immutable content store)
- **Temporal** (vendored compose from `temporalio/samples-server`)

Secrets and connection defaults are resolved exclusively through [`fnox.toml`](fnox.toml):

```bash
fnox exec -- mise run verify
mise watch verify
```

## Contracts, SDK & Verification

OpenAPI snapshot parity and stateful contract fuzzing:

```bash
mise run openapi:gen      # regenerate packages/contracts/openapi.json from FastAPI
mise run openapi:check    # fail on schema drift against committed snapshot
mise run api-contract     # run Schemathesis property fuzzing against live API
```

TypeScript SDK generation and drift checks:

```bash
mise run sdk:gen          # regenerate packages/sdk/src from openapi.json (idempotent)
mise run sdk:lint         # lint generated SDK with Biome
mise run sdk:check        # typecheck generated SDK with tsc --noEmit
mise run sdk:drift        # assert committed SDK matches regenerated output
```

Focused domain & replay gates:

```bash
mise run temporal:replay-test   # Temporal workflow replay determinism gate
mise run worldmodel:test        # world-model graph, embedding & simulation tests
mise run web:smoke              # boot built Next.js console against live API
mise run web:e2e                # Playwright trace replay -> audit -> facts flow
```

See [`docs/adr/`](docs/adr/) for the Architecture Decision Records covering toolchain orchestration, immutable evidence ingestion, temporal facts, and the decision-trace ledger.

## License

Licensed under the [Apache License 2.0](LICENSE).
