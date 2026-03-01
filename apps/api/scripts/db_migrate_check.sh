#!/usr/bin/env bash
set -euo pipefail

# Called from mise task under fnox exec; venv is active, alembic is in PATH.
alembic upgrade head
alembic check
