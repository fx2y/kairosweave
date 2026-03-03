#!/usr/bin/env bash
set -euo pipefail

if [ -z "${WEB_URL:-}" ]; then
  echo "WEB_URL is required" >&2
  exit 64
fi

html_file="$(mktemp)"
facts_file="$(mktemp)"
score_file="$(mktemp)"
trap 'rm -f "${html_file}" "${facts_file}" "${score_file}"' EXIT

curl -fsS "${WEB_URL}/" >"${html_file}"
grep -Fq "Contract-first evidence graph." "${html_file}"
grep -Fq "System Health" "${html_file}"
grep -Fq "Entity Search" "${html_file}"
grep -Fq "Context Bundle" "${html_file}"

curl -fsS "${WEB_URL}/facts" >"${facts_file}"
grep -Fq "Virtualized Fact Table" "${facts_file}"

curl -fsS "${WEB_URL}/scoreboard" >"${score_file}"
grep -Fq "Offline Eval Scoreboard" "${score_file}"

health_calls="$(grep -Fc 'GET /healthz HTTP/1.1" 200 OK' .cache/mise/api.log || true)"
search_calls="$(grep -Fc 'GET /api/v1/entity/search?q=example HTTP/1.1" 200 OK' .cache/mise/api.log || true)"
context_calls="$(grep -Fc 'POST /api/v1/context HTTP/1.1" 200 OK' .cache/mise/api.log || true)"

[ "${health_calls}" -ge 2 ]
[ "${search_calls}" -ge 1 ]
[ "${context_calls}" -ge 1 ]
