#!/usr/bin/env bash
# Local demo with only Docker and Git (DEP-015). Same steps as the make targets.
#   scripts/demo.sh up       build and start the demo, wait until every service is healthy
#   scripts/demo.sh down     stop the demo, keep its data
#   scripts/demo.sh reset    stop the demo and delete its data (next "up" starts fresh)
#   scripts/demo.sh status   one PASS/FAIL line per container and per check (sign-in, APIs)
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
compose=(docker compose --env-file .env -f compose/dev.yml)
services=(postgres keycloak minio valkey mailpit compact compact-issuer web)

containers() {
  local failed=0 service state health
  for service in "${services[@]}"; do
    state=$("${compose[@]}" --profile demo ps --all --format '{{.State}} {{.Health}}' "$service" 2>/dev/null | head -n 1)
    health=${state#* }
    state=${state%% *}
    if [ "$state" = running ] && { [ "$health" = healthy ] || [ "$health" = "$state" ] || [ -z "$health" ]; }; then
      echo "PASS container $service: ${health:-running}"
    else
      echo "FAIL container $service: ${state:-missing} ${health}"
      failed=1
    fi
  done
  return "$failed"
}

case "${1:-}" in
  up)
    "${compose[@]}" --profile demo up -d --build --wait --wait-timeout 600
    "${compose[@]}" --profile seed run --rm --no-deps demo-seed
    port=${WEB_PORT:-$(sed -n 's/^WEB_PORT=\([0-9][0-9]*\).*/\1/p' .env | head -n 1)}
    echo "Arkaa demo: http://localhost:${port:-4200}  (user tenant-admin, password dev-only-password; synthetic data)"
    ;;
  down)
    "${compose[@]}" --profile demo --profile distributed down --remove-orphans
    ;;
  reset)
    "${compose[@]}" --profile demo --profile distributed down --remove-orphans --volumes
    ;;
  status)
    failed=0
    containers || failed=1
    "${compose[@]}" --profile demo --profile check run --rm --no-deps demo-check || failed=1
    exit "$failed"
    ;;
  *)
    echo "usage: $0 up|down|reset|status" >&2
    exit 2
    ;;
esac
