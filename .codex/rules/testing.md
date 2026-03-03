---
description: Determinism, DB isolation, fuzzing
paths: ["tests/**", "scripts/**", "packages/contracts/**"]
---
# TESTING & CONTRACTS
**ISOLATION**: Ephemeral `testcontainers` per session. Per-test `ROLLBACK` via nested savepoints. Zero state bleed.
**FIXTURES**: DB state strictly via domain EVENTS. No raw SQL injection.
**FUZZING**: `schemathesis` against live app OpenAPI. All schemas/inputs documented (201/400/422). Hostile Unicode/null bytes cleanly rejected (400/422). 422 on valid schema = bug.
**MIGRATION**: `alembic upgrade head` + `alembic check` (model vs migration drift = FATAL).
**LIVE E2E**: Minimal smoke (CMD escaped `$`, `set -euo pipefail`). Web verify strictly Next app boot + real SDK I/O (no mocks).