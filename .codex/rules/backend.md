---
description: System architecture, Temporal compose, pgvector
paths: ["src/**", "infra/**", "docker-compose*.yml"]
---
# ARCHITECTURE & INFRA

- **SoC Strictness**: 
  - `src/api/`: FastAPI routes. THIN. HTTP translation only. Validates stream/kind token patterns. Maps SQL payload exceptions -> `422`. `500`s forbidden. Document parser `400`.
  - `src/domain/`: Pure logic. Event clock center.
  - `src/infra/`: SQLAlchemy repos. External IO.
- **Local Infra (Docker Compose)**:
  - `pgvector/pgvector:pg18-trixie`. Map host `5434` (dodging `5432` collision). Data volume: `/var/lib/postgresql/data`.
  - Temporal: Vendored official compose. Patched ports to avoid app collision (Temporal PG: `5433`, UI: `8088`).
  - MinIO: Official image.
