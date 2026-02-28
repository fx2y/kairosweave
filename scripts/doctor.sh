#!/usr/bin/env bash
set -euo pipefail

required=(mise fnox docker jq)
for tool in "${required[@]}"; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "missing tool: $tool" >&2
    exit 1
  fi
done

# Ensure Docker daemon is reachable before any compose-based workflow.
docker info >/dev/null 2>&1 || {
  echo "docker daemon unavailable" >&2
  exit 1
}

fnox version >/dev/null
mise --version >/dev/null

echo "doctor=ok"
