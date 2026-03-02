---
description: Deterministic testing, DB isolation, OpenAPI fuzzing
paths: ["tests/**", "scripts/**", "packages/contracts/**"]
---
# TESTING, DETERMINISM & FUZZING

- **DB ISOLATION**: Ephemeral `testcontainers` per session. Per-test `ROLLBACK` via nested savepoints. Zero state bleed.
- **FIXTURES**: Seed DB strictly via domain EVENTS. No raw SQL state injection.
- **CONTRACT FUZZING**:
  - `schemathesis` fuzzes live app against OpenAPI.
  - MUST document all emitted schemas (201 responses, 400/422 Problem shapes) and all inputs.
  - Handles hostile Unicode/null bytes cleanly (returns 400/422, never 500). 422 rejected on valid schema is a fuzzing bug.
- **MIGRATIONS**: Tests run `alembic upgrade head` AND `alembic check` (model vs migration drift=FATAL).
- **LIVE SMOKE**:
  - Minimal e2e smoke tests (CMD escaped `$`, `set -euo pipefail`).
  - Web verify requires live Next app boot + real SDK I/O request (no mocks).
