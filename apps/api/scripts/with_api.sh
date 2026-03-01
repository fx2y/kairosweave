#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "usage: $0 <command...>" >&2
  exit 64
fi

api_port="${API_PORT:-8000}"
api_host="127.0.0.1"
api_url="http://${api_host}:${api_port}"
log_file=".cache/mise/api.log"
mkdir -p .cache/mise

uv run uvicorn kairosweave.main:app --host "${api_host}" --port "${api_port}" >"${log_file}" 2>&1 &
server_pid="$!"

cleanup() {
  if kill -0 "${server_pid}" 2>/dev/null; then
    kill "${server_pid}" >/dev/null 2>&1 || true
    wait "${server_pid}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

for _ in $(seq 1 60); do
  if curl -fsS "${api_url}/healthz" >/dev/null; then
    "$@"
    exit 0
  fi

  if ! kill -0 "${server_pid}" 2>/dev/null; then
    cat "${log_file}" >&2
    exit 1
  fi

  sleep 1
done

echo "api did not become healthy in time" >&2
cat "${log_file}" >&2
exit 1
