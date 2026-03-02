---
description: Build DAG, caching, static analysis
paths: ["**/*"]
---
# TOOLCHAIN & VERIFY DAG

- **SPEED DOCTRINE**: Sub-second loops. `uv+ruff` (Py). `pnpm+biome` (TS). Slow tools BANNED.
- **DAG CACHING**: Explicit `sources`/`outputs.auto=true` in `mise.toml`. Reruns skip clean subgraphs. Exclude generated files (`.next`, `__pycache__`) from sources to prevent cache poisoning.
- **PARALLEL VERIFY**: Isolate networked tests (e.g. `API_PORT=8001..8005`). Maximize `MISE_JOBS`.
- **PYTHON STATIC**: `ruff format . && ruff check --fix .`. `pyright` strictly scoped to `src/` (tests untyped for speed).
- **TS STATIC**: `biome check --write .`. `tsBuildInfoFile` strictly in `.cache/` (untracked). No network-coupled builds (`next/font/google` BANNED).
- **GENERATED CODE**: `openapi:gen` & `sdk:gen` MUST be formatted (`jq -S`, `biome`). Check idempotence via `sdk:drift`, not dirty tree checks.
- **PREFLIGHT**: `mise run doctor` strictly gates execution. `mise down` drops DB dependent stamps.
