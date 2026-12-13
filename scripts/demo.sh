#!/usr/bin/env bash
# Local demo with only Docker and Git (DEP-015). Same steps as the make targets.
#   scripts/demo.sh up       check Docker and the ports, build (up to 3 tries) and start the demo, wait until healthy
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

# The .env setting behind each published port ("service target" -> variable).
port_setting() {
  case "$1 $2" in
    "postgres 5432") echo POSTGRES_PORT ;;
    "keycloak 8080") echo KEYCLOAK_PORT ;;
    "minio 9000") echo MINIO_API_PORT ;;
    "minio 9001") echo MINIO_CONSOLE_PORT ;;
    "valkey 6379") echo VALKEY_PORT ;;
    "mailpit 1025") echo SMTP_PORT ;;
    "mailpit 8025") echo MAILPIT_PORT ;;
    "compact 8081") echo COMPACT_PORT ;;
    "web 8080") echo WEB_PORT ;;
    *) echo "the port of $1" ;;
  esac
}

# "service target published" for every port of the demo, resolved by compose exactly as "up" does
# (shell, then .env with its quoting and comments, then the compose default).
published_ports() {
  "${compose[@]}" --profile demo config | awk '
    /^[^ ]/ { in_services = ($0 == "services:") }
    in_services && /^  [A-Za-z0-9_.-]+:$/ { service = $1; sub(/:$/, "", service) }
    in_services && $1 == "target:" { target = $2 }
    in_services && $1 == "published:" { port = $2; gsub(/"/, "", port); print service, target, port }'
}

# Stops "up" early with a clear message instead of a failure deep inside the image build.
preflight() {
  if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start Docker Desktop, wait until it shows it is running, then run this again." >&2
    return 1
  fi
  # A second "up" on a running demo finds its own ports in use; that is fine.
  [ -z "$("${compose[@]}" --profile demo ps -q 2>/dev/null)" ] || return 0
  local failed=0 ports service target port
  ports=$(published_ports) || return 1
  while read -r service target port; do
    [ -n "$port" ] || continue
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then
      echo "Port $port ($service) is already in use by another program. Stop that program, or set a free port in .env ($(port_setting "$service" "$target")=<port>), then run this again." >&2
      failed=1
    fi
  done <<< "$ports"
  return "$failed"
}

# Builds the demo images. Download sites (Maven Central, npm) sometimes refuse a burst of requests
# with "429 Too Many Requests", so the build is tried up to three times before "up" gives up.
# Docker keeps the finished build steps, so a second attempt continues where the first stopped.
build_images() {
  local attempt=1 attempts=${DEMO_BUILD_ATTEMPTS:-3} delay=${DEMO_BUILD_RETRY_DELAY:-60}
  until "${compose[@]}" --profile demo build; do
    if [ "$attempt" -ge "$attempts" ]; then
      echo "The demo images did not build after $attempts attempts. Check the internet connection, wait a few minutes, then run this again." >&2
      return 1
    fi
    echo "The image build failed (attempt $attempt of $attempts). A download site may be limiting requests; trying again in $delay seconds." >&2
    sleep "$delay"
    attempt=$((attempt + 1))
  done
}

case "${1:-}" in
  up)
    preflight || exit 1
    build_images || exit 1
    "${compose[@]}" --profile demo up -d --wait --wait-timeout 600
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
