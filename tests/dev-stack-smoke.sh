#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME="arkaa-dev-smoke-$$"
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
import urllib.error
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

# The web shell client: code flow with PKCE S256 only, local shell redirect only.
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def authorize(**extra):
    query = urllib.parse.urlencode({
        "client_id": "arkaa-web", "response_type": "code", "scope": "openid",
        "redirect_uri": "http://localhost:4200", **extra,
    })
    try:
        with urllib.request.build_opener(NoRedirect).open(
            f"{issuer}/protocol/openid-connect/auth?{query}", timeout=10
        ) as response:
            return response.status, ""
    except urllib.error.HTTPError as error:
        return error.code, error.headers.get("Location") or ""


challenge = {"code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
             "code_challenge_method": "S256"}
assert authorize(**challenge)[0] == 200
status, location = authorize()
assert status == 302 and "error=invalid_request" in location, (status, location)
assert authorize(**challenge, redirect_uri="http://localhost:4201")[0] == 400

# Sign in through the web flow and check the access token the shell receives.
import hashlib
import html
import http.cookiejar
import re

verifier = "dBjftJeZ4CVP-mJ92K9qpgWg3Dn9kwyH2LVbgLDNCe0"
assert base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode() \
    == challenge["code_challenge"]
browser = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), NoRedirect
)
query = urllib.parse.urlencode({
    "client_id": "arkaa-web", "response_type": "code", "scope": "openid",
    "redirect_uri": "http://localhost:4200", **challenge,
})
with browser.open(f"{issuer}/protocol/openid-connect/auth?{query}", timeout=10) as response:
    form = re.search(r'<form[^>]*id="kc-form-login"[^>]*action="([^"]+)"', response.read().decode())
assert form, "login form not found"
credentials = urllib.parse.urlencode({"username": "doctor", "password": "dev-only-password"}).encode()
try:
    browser.open(html.unescape(form.group(1)), credentials, timeout=10)
    raise AssertionError("sign-in did not redirect to the shell")
except urllib.error.HTTPError as error:
    status, location = error.code, error.headers.get("Location") or ""
assert status == 302 and location.startswith("http://localhost:4200"), (status, location)
code = urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["code"][0]
body = urllib.parse.urlencode({
    "grant_type": "authorization_code", "client_id": "arkaa-web", "code": code,
    "redirect_uri": "http://localhost:4200", "code_verifier": verifier,
}).encode()
with urllib.request.urlopen(f"{issuer}/protocol/openid-connect/token", body, timeout=10) as response:
    payload = json.load(response)["access_token"].split(".")[1]
claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
audience = claims.get("aud") if isinstance(claims.get("aud"), list) else [claims.get("aud")]
assert "arkaa-platform" in audience, claims.get("aud")
assert claims["tenant_id"] == "00000000-0000-4000-8000-000000000001", claims
PY

COMPOSE_PROFILES=distributed make up
"${compose[@]}" --profile distributed exec -T kafka /opt/kafka/bin/kafka-topics.sh \
  --bootstrap-server localhost:9092 --list
make down
test -z "$("${compose[@]}" --profile distributed ps -aq)"
test -n "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
make reset
test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$COMPOSE_PROJECT_NAME")"
trap - EXIT
