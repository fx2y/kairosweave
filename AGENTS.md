# ∇ KAIROSWEAVE POLICIES

## INVARIANTS (HARD)
- **100% MISE**: NO bespoke runners (`npm/uv/pytest` directly = fatal). All execution goes through `mise run <task>`.
- **0 SECRETS**: NO `.env`. `fnox` ONLY. Secrets surface strictly inside `fnox exec -- mise run <task>`.
- **CI/LOCAL PARITY**: CI identically runs `mise run verify` via `jdx/mise-action`. NO custom CI scripts.
- **CONTRACT = SOT**: OpenAPI snapshot committed. CI drift = fatal. Schemathesis fuzzing enforces 100% compliance.
- **SPEED DOCTRINE**: Sub-sec dev loops. Aggressive caching. BANNED: slow tools. BLESSED: `uv+ruff`, `pnpm+biome`.

## BOOTSTRAP & DEV LOOP
- Bootstrap: `mise install && fnox exec -- mise run up && fnox exec -- mise run verify`
- Watch: `mise watch verify` (parallel, incremental via `watchexec`).
- Env: Symlink `fnox` and `watchexec` to `~/.local/bin` for shell unblocking.

## MEMORY HIERARCHY
- `@.codex/rules/toolchain.md` (DAG, Deps, Formatting)
- `@.codex/rules/backend.md` (Architecture, FastAPI, Infra)
- `@.codex/rules/testing.md` (Determinism, DB, Contract Fuzzing)
