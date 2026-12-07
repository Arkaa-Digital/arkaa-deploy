#!/usr/bin/env bash
# Smoke test for make demo (DEP-014). Needs Docker and arkaa-platform / arkaa-web checked out
# next to arkaa-deploy (or PLATFORM_SRC / WEB_SRC). Signs in as the demo user (tests/demo_signin.py),
# loads the session and signs out. KEEP_DEMO=1 leaves the profile running for further tests.
set -euo pipefail

cd "$(dirname "$0")/.."
compose=(docker compose --env-file .env -f compose/dev.yml --profile demo)
if [ "${KEEP_DEMO:-0}" != 1 ]; then trap 'make demo-reset' EXIT; fi

make demo
web="http://localhost:${WEB_PORT:-4200}"

# Shell and runtime configuration are served.
curl -fsS "$web/" | grep -q '<body'
test "$(curl -fsS "$web/assets/config.json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["authority"])')" \
  = "http://localhost:8080/realms/arkaa-dev"

# The platform sees the browser issuer from inside its own network namespace. The sidecar binds
# 127.0.0.1 (busybox wget may try ::1 first for "localhost"; the JVM uses IPv4).
"${compose[@]}" exec -T compact wget -q -O /dev/null \
  http://127.0.0.1:8080/realms/arkaa-dev/.well-known/openid-configuration

# The session endpoint is reached through the shell proxy and refuses an anonymous call.
status=$(curl -s -o /dev/null -w '%{http_code}' "$web/api/v1/me")
test "$status" = 401

# Sign-in with the demo user, the authenticated session and sign-out.
python3 tests/demo_signin.py

echo "demo smoke passed"
