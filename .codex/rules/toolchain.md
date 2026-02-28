---
description: Build DAG, caching, and static analysis tools
paths: ["**/*"]
---
# TOOLCHAIN & VERIFY DAG

- **DAG Caching**: ALWAYS define `sources` / `outputs.auto=true` in `mise.toml`. Reruns MUST skip clean subgraphs.
- **Parallel Safety**: Optimize concurrency (`MISE_JOBS`). Isolate networked tests via port partitioning (`API_PORT=8001..8005`).
- **Preflight Guards**: `mise run doctor` strictly gates `mise run up` to verify toolchain + docker daemon before execution.
- **Python (uv+ruff)**: 
  - Enforce `ruff format . && ruff check --fix .`.
  - `pyright` scope strictly limited to `src/` (ignore `tests/` for speed/signal). Tests validated by runtime + ruff.
- **TS (pnpm+biome)**: Single-command hygiene via `biome check --write .`.
