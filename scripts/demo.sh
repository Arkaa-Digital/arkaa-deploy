#!/usr/bin/env bash
# Local demo with only Docker and Git (DEP-015). Same steps as the make targets.
#   scripts/demo.sh up       check Docker and the ports, build and start the demo, wait until healthy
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

# The port compose publishes for a service: the shell value, then .env, then the compose default.
env_port() {
  local value=${!1:-}
  [ -n "$value" ] || value=$(sed -n "s/^$1=\([0-9][0-9]*\).*/\1/p" .env | head -n 1)
  echo "${value:-$2}"
}

# Stops "up" early with a clear message instead of a failure deep inside the image build.
preflight() {
  if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start Docker Desktop, wait until it shows it is running, then run this again." >&2
    return 1
  fi
  # A second "up" on a running demo finds its own ports in use; that is fine.
  [ -z "$("${compose[@]}" --profile demo ps -q 2>/dev/null)" ] || return 0
  local failed=0 pair var port
  for pair in POSTGRES_PORT:5432 KEYCLOAK_PORT:8080 MINIO_API_PORT:9000 MINIO_CONSOLE_PORT:9001 \
    VALKEY_PORT:6379 SMTP_PORT:1025 MAILPIT_PORT:8025 COMPACT_PORT:8081 WEB_PORT:4200; do
    var=${pair%%:*}
    port=$(env_port "$var" "${pair#*:}")
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      echo "Port $port is already in use by another program. Stop that program, or set a free port in .env ($var=<port>), then run this again." >&2
      failed=1
    fi
  done
  return "$failed"
}

case "${1:-}" in
  up)
    preflight || exit 1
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
