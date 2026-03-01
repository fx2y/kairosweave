# Kairosweave

Mise-first local/CI workflow with fnox-managed secrets, deterministic DB/API contracts, and fast incremental verification.

## One-command onboarding

```bash
mise install
mise run doctor
mise run up
mise run verify
```

All install/run/verify flows are exposed via `mise` tasks.

## Secrets

Secrets are resolved exclusively through `fnox.toml`.

```bash
fnox exec -- mise run verify
```

## Local loop

```bash
mise run verify
mise watch verify
MISE_JOBS=12 mise run verify
```

## Infra

`mise run up` starts:
- Postgres + pgvector (`pgvector/pgvector:pg18-trixie`)
- MinIO (official image)
- Temporal (vendored official compose from `temporalio/samples-server`)

## Contract checks

```bash
mise run openapi:gen
mise run openapi:check
mise run api-contract
```

OpenAPI snapshot is committed at `packages/contracts/openapi.json`; drift fails verification.

## SDK

TypeScript client is generated from the committed snapshot and stored at `packages/sdk/src/`.

```bash
mise run sdk:gen    # regenerate (idempotent)
mise run sdk:check  # typecheck
mise run sdk:drift  # assert committed SDK matches snapshot (C12)
```

The Next.js app (`apps/web`) consumes the SDK via `transpilePackages`.

## Mention pipeline

Content → regex extraction (emails→Person entities, URLs→Organization entities) → idempotent upsert into `mention` table via ON CONFLICT DO NOTHING (span uniqueness). Optional LLM adapter composable via `ExtractorProtocol`.
