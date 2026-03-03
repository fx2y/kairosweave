---
description: Build DAG, static analysis, execution
paths: ["**/*"]
---
# TOOLCHAIN: SPEED & DAG INVARIANTS
**SPEED DOCTRINE**: Sub-second loops. Py=`uv+ruff`. TS=`pnpm+biome`. Banned: slow stacks, direct env/deps calls.
**DAG**: `mise.toml` parallel execution. Explicit `sources`/`outputs.auto=true`. Reruns skip clean subgraphs. Exclude generated dirs (`.next`, `__pycache__`) from sources. Networked test isolation (e.g. ports 8001-8005).
**STATIC**: Py: `ruff format/check`. `pyright` in `src/` ONLY (tests untyped=fast). TS: `biome check --write`. No network-coupled builds.
**GENERATION**: `openapi:gen`/`sdk:gen` MUST be formatted (`jq -S`, `biome`). `sdk:drift` checks idempotence.
**GATES**: `mise run doctor` preflight. `mise down` drops DB stamps.