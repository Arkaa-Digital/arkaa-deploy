#!/usr/bin/env bash
# DEP-004: run the compact runtime and the web shell on a kind cluster and serve the shell at
# http://localhost:4200 for the end-to-end smoke (tests/integration_smoke.py).
#
# Usage: bash scripts/kind-integration.sh up|down
# Needs Docker, kind, kubectl, helm and python3 with PyYAML and jsonschema (PYTHON overrides
# python3). PLATFORM_SRC and WEB_SRC point at checkouts of arkaa-platform and arkaa-web, as for
# the demo.
#
# up: PostgreSQL and Keycloak start from compose/dev.yml on the runner (synthetic dev realm);
# the platform and web images are built from source and loaded into a kind cluster; the demo
# manifest is rendered and both charts are installed with those images; the two database and
# identity Secrets are created for this throw-away cluster only; the demo seed is loaded after the
# runtime has migrated; a local proxy serves the shell and /api/ on localhost:4200 the way the
# ingress does in a customer cluster. Synthetic data only.
set -euo pipefail

ACTION=${1:-up}
MANIFEST=${MANIFEST:-customers/demo.yaml}
PYTHON=${PYTHON:-python3}
CLUSTER=${KIND_CLUSTER:-arkaa-it}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
STATE="$ROOT/build/integration"
cd "$ROOT"
bash scripts/env-secrets.sh
compose=(docker compose --env-file .env -f compose/dev.yml)

env_value() { sed -n "s/^$1=//p" .env | head -n 1; }

down() {
  if [ -f "$STATE/port-forward.pids" ]; then
    xargs -r kill <"$STATE/port-forward.pids" 2>/dev/null || true
    rm -f "$STATE/port-forward.pids"
  fi
  docker rm -f arkaa-it-proxy >/dev/null 2>&1 || true
  kind delete cluster --name "$CLUSTER" >/dev/null 2>&1 || true
  "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
}

if [ "$ACTION" = down ]; then
  down
  exit 0
fi
[ "$ACTION" = up ] || { echo "Usage: $0 up|down" >&2; exit 2; }

field() {
  "$PYTHON" -c 'import functools, sys, yaml; print(functools.reduce(lambda d, k: d[k], sys.argv[2:], yaml.safe_load(open(sys.argv[1]))))' "$@"
}

mkdir -p "$STATE"
DB_USER=$(env_value DB_USER)
DB_PASSWORD=$(env_value DB_PASSWORD)
echo "Starting PostgreSQL and Keycloak"
"${compose[@]}" up -d --wait postgres keycloak

echo "Building the platform and web images"
"${compose[@]}" --profile demo build compact web

if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --wait 180s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null
kind load docker-image --name "$CLUSTER" arkaa-platform:demo arkaa-web:demo

# The kind node and the compose services share the "kind" Docker network, so pods reach the
# database and Keycloak by container address.
address() {
  local id
  id=$("${compose[@]}" ps -q "$1")
  docker network connect kind "$id" 2>/dev/null || true
  docker inspect -f '{{with index .NetworkSettings.Networks "kind"}}{{.IPAddress}}{{end}}' "$id"
}
PG_IP=$(address postgres)
KC_IP=$(address keycloak)
# The runtime reads the issuer's discovery document at start-up and checks every token against
# it, so the issuer must be one address that the browser on this machine and the pods both reach:
# Keycloak's address on the kind network (localhost inside a pod is the pod itself).
REALM="http://$KC_IP:8080/realms/arkaa-dev"

echo "Rendering $MANIFEST"
"$PYTHON" scripts/render_customer.py "$MANIFEST" --out "$STATE/render"
NS=$(field "$MANIFEST" argocd namespace)
kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -

# Test-cluster Secrets with the dev values from .env; customer clusters provide their own.
kubectl -n "$NS" create secret generic arkaa-database --dry-run=client -o yaml \
  --from-literal=SPRING_DATASOURCE_URL="jdbc:postgresql://$PG_IP:5432/arkaa" \
  --from-literal=SPRING_DATASOURCE_USERNAME="$DB_USER" \
  --from-literal=SPRING_DATASOURCE_PASSWORD="$DB_PASSWORD" | kubectl apply -f -
# Tokens carry the issuer the browser used (REALM); the runtime checks that issuer and reads the
# signing keys from the same address.
kubectl -n "$NS" create secret generic arkaa-identity --dry-run=client -o yaml \
  --from-literal=SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_ISSUER_URI="$REALM" \
  --from-literal=SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_JWK_SET_URI="http://$KC_IP:8080/realms/arkaa-dev/protocol/openid-connect/certs" \
  --from-literal=ARKAA_SESSION_PREVIEW_USER="$(sed -n 's/^ *ARKAA_SESSION_PREVIEW_USER: *//p' compose/dev.yml | head -n 1)" \
  | kubectl apply -f -
# The compact runtime starts each service of the manifest with its own database settings and gives
# the patient identifier keys to the patient service only (CORE-040). This throw-away cluster uses
# the dev account for every service and fresh synthetic keys (facility token signing key of the auth
# service, patient identifier keys) on each run.
FACILITY_KEY=$(openssl rand -base64 32)

# The auth service checks every session against the tenant's account directory (CORE-007), which
# it reads over HTTPS only. Keycloak runs plain HTTP here, so an in-cluster TLS front with a
# throw-away certificate serves the directory, the runtime trusts only that certificate (mounted
# from arkaa-trust), and a service-account client with view-users alone reads the accounts.
DIR_HOST="keycloak-directory.$NS.svc"
DIR_URL="https://$DIR_HOST:8443"
TLS="$STATE/directory-tls"
rm -rf "$TLS" && mkdir -p "$TLS"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=$DIR_HOST" \
  -addext "subjectAltName=DNS:$DIR_HOST" -keyout "$TLS/tls.key" -out "$TLS/tls.crt" 2>/dev/null
TRUST_PASSWORD=$(openssl rand -hex 16)
# Store passwords reach keytool through the environment, never on a command line.
STOREPASS="$TRUST_PASSWORD" docker run --rm -e STOREPASS --user "$(id -u):$(id -g)" -v "$TLS:/tls" \
  eclipse-temurin:25-jre keytool -importcert -noprompt \
  -alias directory -file /tls/tls.crt -keystore /tls/truststore.p12 -storetype PKCS12 \
  -storepass:env STOREPASS >/dev/null
kubectl -n "$NS" create secret tls keycloak-directory-tls --dry-run=client -o yaml \
  --cert="$TLS/tls.crt" --key="$TLS/tls.key" | kubectl apply -f -
kubectl -n "$NS" create secret generic arkaa-trust --dry-run=client -o yaml \
  --from-file=truststore.p12="$TLS/truststore.p12" | kubectl apply -f -
kubectl -n "$NS" create configmap keycloak-directory --dry-run=client -o yaml --from-file=default.conf=/dev/stdin <<EOF | kubectl apply -f -
server {
  listen 8443 ssl;
  ssl_certificate /etc/tls/tls.crt;
  ssl_certificate_key /etc/tls/tls.key;
  # Keycloak names the issuer after the Host it is asked on, so the front asks with the realm's
  # own address: service tokens fetched here (DEP-020) carry the issuer every service checks.
  location / { proxy_pass http://$KC_IP:8080; proxy_set_header Host $KC_IP:8080; }
}
EOF
kubectl -n "$NS" apply -f - <<EOF
apiVersion: apps/v1
kind: Deployment
metadata: {name: keycloak-directory}
spec:
  selector: {matchLabels: {app: keycloak-directory}}
  template:
    metadata: {labels: {app: keycloak-directory}}
    spec:
      containers:
        - name: tls
          image: nginxinc/nginx-unprivileged:1.29-alpine
          ports: [{containerPort: 8443}]
          volumeMounts:
            - {name: conf, mountPath: /etc/nginx/conf.d, readOnly: true}
            - {name: tls, mountPath: /etc/tls, readOnly: true}
      volumes:
        - {name: conf, configMap: {name: keycloak-directory}}
        - {name: tls, secret: {secretName: keycloak-directory-tls}}
---
apiVersion: v1
kind: Service
metadata: {name: keycloak-directory}
spec:
  selector: {app: keycloak-directory}
  ports: [{port: 8443, targetPort: 8443}]
EOF
kcadm() { "${compose[@]}" exec -T keycloak /opt/keycloak/bin/kcadm.sh "$@"; }
kcadm config credentials --server http://localhost:8080 --realm master \
  --user "$(env_value KC_BOOTSTRAP_ADMIN_USERNAME)" --password "$(env_value KC_BOOTSTRAP_ADMIN_PASSWORD)" >/dev/null
DIR_SECRET=$(openssl rand -hex 24)
kcadm create clients -r arkaa-dev -s clientId=arkaa-directory -s publicClient=false \
  -s serviceAccountsEnabled=true -s standardFlowEnabled=false -s directAccessGrantsEnabled=false \
  >/dev/null 2>&1 || true
DIR_CLIENT=$(kcadm get clients -r arkaa-dev -q clientId=arkaa-directory --fields id \
  | "$PYTHON" -c 'import json, sys; print(json.load(sys.stdin)[0]["id"])')
kcadm update "clients/$DIR_CLIENT" -r arkaa-dev -s "secret=$DIR_SECRET"
kcadm add-roles -r arkaa-dev --uusername service-account-arkaa-directory \
  --cclientid realm-management --rolename view-users
# arkaa.<service>.* reaches a service of the compact runtime only as named properties, so the
# auth directory settings and the service credentials the patient, organisation and auth services
# check export ids with (DEP-020) travel as SPRING_APPLICATION_JSON; secrets through the environment.
AUTH_SETTINGS=$(ARKAA_DIRECTORY_SECRET="$DIR_SECRET" ARKAA_FACILITY_KEY="$FACILITY_KEY" \
  ARKAA_PATIENT_SERVICE_SECRET="$(env_value ARKAA_PATIENT_SERVICE_SECRET)" \
  ARKAA_ORGANISATION_SERVICE_SECRET="$(env_value ARKAA_ORGANISATION_SERVICE_SECRET)" \
  ARKAA_AUTH_SERVICE_SECRET="$(env_value ARKAA_AUTH_SERVICE_SECRET)" \
  "$PYTHON" scripts/compact_settings.py "$DIR_URL")

# Calls between the services of the compact runtime are HTTPS-only (CORE-046): a throw-away key
# store for 127.0.0.1 on each run, mounted from arkaa-internal-tls. Without it the services refuse
# every export id (no audit address), never fall back to plain HTTP.
INTERNAL_PASSWORD=$(openssl rand -hex 16)
STOREPASS="$INTERNAL_PASSWORD" docker run --rm -e STOREPASS --user "$(id -u):$(id -g)" -v "$TLS:/tls" \
  eclipse-temurin:25-jre keytool -genkeypair \
  -alias compact-internal -keyalg EC -groupname secp256r1 -dname CN=127.0.0.1 -ext SAN=ip:127.0.0.1 \
  -validity 2 -storetype PKCS12 -keystore /tls/internal.p12 -storepass:env STOREPASS >/dev/null
kubectl -n "$NS" create secret generic arkaa-internal-tls --dry-run=client -o yaml \
  --from-file=keystore.p12="$TLS/internal.p12" | kubectl apply -f -

services=()
for service in AUDIT AUTH ORGANISATION CONFIGURATION WORKFLOW PATIENT; do
  services+=(--from-literal="ARKAA_COMPACT_SERVICES_${service}_URL=jdbc:postgresql://$PG_IP:5432/arkaa"
    --from-literal="ARKAA_COMPACT_SERVICES_${service}_USERNAME=$DB_USER"
    --from-literal="ARKAA_COMPACT_SERVICES_${service}_PASSWORD=$DB_PASSWORD")
done
kubectl -n "$NS" create secret generic arkaa-compact-services --dry-run=client -o yaml "${services[@]}" \
  --from-literal=ARKAA_AUTH_FACILITY_KEY="$FACILITY_KEY" \
  --from-literal=SPRING_APPLICATION_JSON="$AUTH_SETTINGS" \
  --from-literal=JAVA_TOOL_OPTIONS="-Djavax.net.ssl.trustStore=/etc/arkaa/trust/truststore.p12 -Djavax.net.ssl.trustStoreType=PKCS12 -Djavax.net.ssl.trustStorePassword=$TRUST_PASSWORD" \
  --from-literal=ARKAA_PATIENT_KEY_VERSION=it \
  --from-literal=ARKAA_COMPACT_INTERNAL_TLS_KEY_STORE_PASSWORD="$INTERNAL_PASSWORD" \
  --from-literal=ARKAA_PATIENT_ENCRYPTION_KEY="$(openssl rand -base64 32)" \
  --from-literal=ARKAA_PATIENT_SEARCH_KEY="$(openssl rand -base64 32)" \
  | kubectl apply -f -

# Schemas as on a customer server (CORE-051, DEP-022): the administrator provisions the service
# schemas and roles, the runtime chart's pre-install Job migrates each schema of the manifest as
# that schema's owner role with the runtime image, and provisioning runs again once the runtime is
# up to grant the application roles their new tables.
PLATFORM_DIR=$(cd compose && cd "${PLATFORM_SRC:-../../arkaa-platform}" && pwd)
provision() {
  "${compose[@]}" exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U "$DB_USER" -d arkaa \
    <"$PLATFORM_DIR/config/provision-service-schemas.sql"
}
echo "Provisioning the service schemas"
provision
# A migration login of its own, as on a customer server: a member of the owner roles of the
# manifest's schemas only, never a superuser and never the login the runtime serves with. Its
# password reaches PostgreSQL on stdin and its Secret through a file descriptor, never a command line.
MIGRATOR=arkaa_migrator
MIGRATOR_PASSWORD=$(openssl rand -hex 24)
[ "$MIGRATOR" != "$DB_USER" ] || { echo "The migration login must differ from the runtime's" >&2; exit 1; }
"${compose[@]}" exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U "$DB_USER" -d arkaa <<SQL
DO \$\$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '$MIGRATOR') THEN
    ALTER ROLE $MIGRATOR LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$MIGRATOR_PASSWORD';
  ELSE
    CREATE ROLE $MIGRATOR LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD '$MIGRATOR_PASSWORD';
  END IF;
END
\$\$;
GRANT audit_service_owner, auth_service_owner, organisation_service_owner, configuration_service_owner,
  workflow_service_owner, patient_service_owner TO $MIGRATOR;
SQL
kubectl -n "$NS" create secret generic arkaa-schema-migration --dry-run=client -o yaml \
  --from-env-file=<(printf 'ARKAA_COMPACT_MIGRATION_URL=%s\nARKAA_COMPACT_MIGRATION_USERNAME=%s\nARKAA_COMPACT_MIGRATION_PASSWORD=%s\n' \
    "jdbc:postgresql://$PG_IP:5432/arkaa" "$MIGRATOR" "$MIGRATOR_PASSWORD") | kubectl apply -f -

echo "Installing the runtime and web charts"
RUNTIMES=()
for values in "$STATE"/render/*.values.yaml; do
  name=$(field "$values" name)
  RUNTIMES+=("$name")
  helm upgrade --install "$name" charts/arkaa-runtime -n "$NS" -f "$values" --set image=arkaa-platform:demo \
    --set secrets.trust.name=arkaa-trust --set secrets.internalTls.name=arkaa-internal-tls \
    --set migrations.enabled=true
done
# The smoke path runs on the live services: facility selection (auth), facilities (organisation),
# patient registration (patients), record history and export registration (audit); other screens
# keep their in-memory adapters here.
helm upgrade --install arkaa-web charts/arkaa-web -n "$NS" -f "$STATE/render/web/shell.values.yaml" \
  --set image=arkaa-web:demo --set config.authority="$REALM" --set config.apiBaseUrl=/api/ \
  --set-json 'config.liveApis=["auth","organisation","patients","audit"]'

for name in "${RUNTIMES[@]}" arkaa-web; do
  if ! kubectl -n "$NS" rollout status "deployment/$name" --timeout=420s; then
    kubectl -n "$NS" describe pods -l "app.kubernetes.io/name=$name" | tail -40 >&2
    kubectl -n "$NS" logs "deployment/$name" --tail=200 >&2 || true
    exit 1
  fi
done

echo "Provisioning the service schemas for their new tables"
provision

echo "Loading the demo seed (synthetic tenant, facilities, number series)"
"${compose[@]}" --profile seed run --rm --no-deps demo-seed

echo "Serving the shell and /api/ on localhost:4200"
: >"$STATE/port-forward.pids"
kubectl -n "$NS" port-forward svc/arkaa-web 18080:8080 >"$STATE/pf-web.log" 2>&1 &
echo $! >>"$STATE/port-forward.pids"
kubectl -n "$NS" port-forward "svc/${RUNTIMES[0]}" 18081:8080 >"$STATE/pf-api.log" 2>&1 &
echo $! >>"$STATE/port-forward.pids"
cat >"$STATE/proxy.conf" <<'EOF'
events {}
http {
  server {
    listen 127.0.0.1:4200;
    location /api/ { proxy_pass http://127.0.0.1:18081; proxy_set_header Host $host; }
    location / { proxy_pass http://127.0.0.1:18080; proxy_set_header Host $host; }
  }
}
EOF
docker rm -f arkaa-it-proxy >/dev/null 2>&1 || true
docker run -d --name arkaa-it-proxy --network host \
  -v "$STATE/proxy.conf:/etc/nginx/nginx.conf:ro" nginx:1.29-alpine >/dev/null
for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null http://localhost:4200/assets/config.json; then
    echo "Integration cluster: http://localhost:4200 (runtime ${RUNTIMES[*]}, namespace $NS)"
    exit 0
  fi
  sleep 2
done
echo "The shell did not answer on localhost:4200" >&2
exit 1
