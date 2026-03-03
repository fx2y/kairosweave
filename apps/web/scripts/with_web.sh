#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "usage: $0 <command...>" >&2
  exit 64
fi

web_port="${WEB_PORT:-3000}"
web_host="127.0.0.1"
web_url="http://${web_host}:${web_port}"
log_file=".cache/mise/web.log"
mkdir -p .cache/mise

fnox exec -- pnpm -C apps/web exec next start --hostname "${web_host}" --port "${web_port}" >"${log_file}" 2>&1 &
server_pid="$!"

cleanup() {
  if kill -0 "${server_pid}" 2>/dev/null; then
    kill "${server_pid}" >/dev/null 2>&1 || true
    wait "${server_pid}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

for _ in $(seq 1 60); do
  if curl -fsS "${web_url}/" >/dev/null 2>&1; then
    WEB_URL="${web_url}" "$@"
    exit 0
  fi

  if ! kill -0 "${server_pid}" 2>/dev/null; then
    cat "${log_file}" >&2
    exit 1
  fi

  sleep 1
done

echo "web did not become healthy in time" >&2
cat "${log_file}" >&2
exit 1
