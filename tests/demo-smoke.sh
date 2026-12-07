#!/usr/bin/env bash
# Smoke test for make demo (DEP-014). Needs Docker and arkaa-platform / arkaa-web checked out
# next to arkaa-deploy (or PLATFORM_SRC / WEB_SRC). The browser sign-in itself is covered by the
# arkaa-web running-stack test (WEB-023) against this profile.
set -euo pipefail

cd "$(dirname "$0")/.."
compose=(docker compose --env-file .env -f compose/dev.yml --profile demo)
trap 'make demo-reset' EXIT

make demo
web="http://localhost:${WEB_PORT:-4200}"

# Shell and runtime configuration are served.
curl -fsS "$web/" | grep -q '<body'
test "$(curl -fsS "$web/assets/config.json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["authority"])')" \
  = "http://localhost:8080/realms/arkaa-dev"

# The platform sees the browser issuer from inside its own network namespace.
"${compose[@]}" exec -T compact wget -q -O /dev/null \
  http://localhost:8080/realms/arkaa-dev/.well-known/openid-configuration

# The session endpoint is reached through the shell proxy and refuses an anonymous call.
status=$(curl -s -o /dev/null -w '%{http_code}' "$web/api/v1/me")
test "$status" = 401

echo "demo smoke passed"
