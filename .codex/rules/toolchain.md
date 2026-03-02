---
description: Build DAG, caching, and static analysis tools
paths: ["**/*"]
---
# TOOLCHAIN & VERIFY DAG

- **SPEED DOCTRINE**: Sub-second dev loops. `uv+ruff` for Python. `pnpm+biome` for TS. Slow tools BANNED.
- **DAG CACHING**: Explicit `sources` / `outputs.auto=true` in `mise.toml`. Reruns skip clean subgraphs.
- **PARALLEL VERIFY**: Isolate networked tests (e.g. `API_PORT=8001..8005`). Maximize `MISE_JOBS`.
- **PYTHON STATIC**: `ruff format . && ruff check --fix .`. `pyright` strictly scoped to `src/` (ignore `tests/` for speed).
- **TS STATIC**: `biome check --write .`. `tsBuildInfoFile` strictly in `.cache/` (never tracked). No network-coupled build steps (e.g., `next/font/google` BANNED, use CSS vars).
- **GENERATED CODE**: `openapi:gen` & `sdk:gen` output MUST be formatted (`jq -S`, `biome`). Check idempotence via hashes, not `git diff` on dirty trees.
- **PREFLIGHT**: `mise run doctor` strictly gates execution.
