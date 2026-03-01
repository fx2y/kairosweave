#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "usage: $0 <output-file>" >&2
  exit 64
fi

output_file="$1"
mkdir -p "$(dirname "${output_file}")"

curl -fsS "http://127.0.0.1:${API_PORT:-8000}/api/v1/openapi.json" | jq -S . >"${output_file}"
