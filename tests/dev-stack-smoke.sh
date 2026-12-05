#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-arkaa-dev-smoke-$}"
export COMPOSE_PROFILES=
compose=(docker compose --env-file .env -f compose/dev.yml)
trap 'make reset' EXIT

make up
test "$("${compose[@]}" config --services | sort | paste -sd, -)" = 'keycloak,mailpit,minio,postgres,valkey'
test "$("${compose[@]}" exec -T postgres psql -U "$("${compose[@]}" exec -T postgres printenv POSTGRES_USER)" -d postgres -Atc 'show server_version_num' | cut -c1-2)" = 17

port=$("${compose[@]}" port keycloak 8080)
issuer="http://$port/realms/arkaa-dev"
curl -fsS "$issuer/.well-known/openid-configuration" >/dev/null

python3 - "$issuer" <<'PY'
import base64
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

issuer = sys.argv[1]
realm = json.loads(Path("compose/keycloak/arkaa-dev-realm.json").read_text())
roles = {
    "super-admin", "tenant-admin", "doctor", "nurse", "front-office",
    "cashier", "billing-manager", "insurance-desk", "pharmacist",
    "lab-technician", "pathologist", "radiologist", "mrd-officer",
    "auditor", "privacy-officer", "patient",
}
assert {user["username"] for user in realm["users"]} == roles
for role in sorted(roles):
    body = urllib.parse.urlencode({
        "grant_type": "password",
        "client_id": "arkaa-dev",
        "username": role,
        "password": "dev-only-password",
    }).encode()
    with urllib.request.urlopen(f"{issuer}/protocol/openid-connect/token", body, timeout=10) as response:
        payload = json.load(response)["access_token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert claims["iss"] == issuer, claims["iss"]
    assert claims["tenant_id"] == "00000000-0000-4000-8000-000000000001", role
    assert role in claims["realm_access"]["roles"], role
PY

COMPOSE_PROFILES=distributed make up
"${compose[@]}" --profile distributed exec -T kafka /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 --list
make down
test -z "$("${compose[@]}" --profile distributed ps -aq)"
test -n "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
make reset
test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
