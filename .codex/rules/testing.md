---
description: Deterministic testing, DB isolation, OpenAPI fuzzing
paths: ["tests/**", "scripts/**", "packages/contracts/**"]
---
# TESTING, DETERMINISM & FUZZING

- **DB ISOLATION**: `testcontainers` `pgvector` PER SESSION. PER-TEST `ROLLBACK`. Zero cross-test state bleed.
- **FIXTURES**: Seed DB strictly via domain EVENTS (append-only clock). No raw SQL state injection.
- **CONTRACT FUZZING**:
  - `schemathesis` fuzzes live app against OpenAPI snapshot.
  - Must explicitly document ALL emitted schemas (e.g., 201 responses, 400/422 `Problem` shapes).
  - API handles hostile Unicode/null bytes cleanly (returns 400/422, never 500).
- **MIGRATIONS**: Test runner executes `alembic upgrade head` AND `alembic check` (model vs migration drift = FATAL).
- **LIVE SMOKE**: 
  - Minimal e2e smoke tests.
  - Web verify requires live Next app boot + real SDK I/O request (no mocks).