---
description: Deterministic testing, DB isolation, OpenAPI fuzzing
paths: ["tests/**", "scripts/**", "packages/contracts/**"]
---
# TESTING & DETERMINISM

- **DB Isolation**: `testcontainers` `pgvector` PER test session. PER-TEST transaction `ROLLBACK`. Zero cross-test state bleed.
- **Event-Driven Fixtures**: Seed DB state strictly via domain EVENTS (append-only clock). NO raw SQL state injection.
- **Migration Strictness**: Test runner MUST execute Alembic `upgrade head` AND `alembic check` (model/migration mismatch = fatal).
- **API Contracts**: 
  - `mise run openapi:gen` dumps `/openapi.json`.
  - `schemathesis run` fuzzes app against snapshot. Forces explicit documentation of `400`/`422`/`201` responses. Undocumented status codes = build failure.
- **E2E Smoke**: Extremely minimal (1-3 core paths). Shift exhaustive coverage to unit/contract layers.
