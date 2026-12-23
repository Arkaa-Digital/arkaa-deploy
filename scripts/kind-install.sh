#!/usr/bin/env bash
# DEP-003: install the rendered app-of-apps of one customer manifest on a kind cluster.
#
# Usage: bash scripts/kind-install.sh [customers/<name>.yaml]   (default: customers/demo.yaml)
# Needs kind, kubectl, helm and python3 with PyYAML and jsonschema (PYTHON overrides python3).
#
# Steps: render the manifest, create a kind cluster, install the pinned Argo CD Application CRD,
# apply the root and child Applications (the API server validates them against the CRD), then
# send every object the runtime and web charts render through a server-side dry run in the runtime
# namespace. No Secret is created or rendered: the charts reference existing Secrets by name only.
set -euo pipefail

MANIFEST=${1:-customers/demo.yaml}
PYTHON=${PYTHON:-python3}
CLUSTER=${KIND_CLUSTER:-arkaa-ci}
ARGO_CRD_URL=https://raw.githubusercontent.com/argoproj/argo-cd/v3.1.9/manifests/crds/application-crd.yaml
ARGO_CRD_SHA256=277acfc67f7d5646c398be72105a80fb8b9ee79706eb08b7d985ffc713b1e2f8

ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
OUT="$WORK/render"

field() {
  # field <yaml file> <key> [<key> ...]: print one value from a YAML file
  "$PYTHON" -c 'import functools, sys, yaml; print(functools.reduce(lambda d, k: d[k], sys.argv[2:], yaml.safe_load(open(sys.argv[1]))))' "$@"
}

echo "Rendering $MANIFEST"
"$PYTHON" "$ROOT/scripts/render_customer.py" "$MANIFEST" --out "$OUT"
CONTROL_NS=$(field "$MANIFEST" argocd controlNamespace)
RUNTIME_NS=$(field "$MANIFEST" argocd namespace)

if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --wait 180s
fi
kubectl config use-context "kind-$CLUSTER" >/dev/null

echo "Installing the Argo CD Application CRD"
curl --fail --silent --show-error --location "$ARGO_CRD_URL" --output "$WORK/application-crd.yaml"
echo "$ARGO_CRD_SHA256  $WORK/application-crd.yaml" | sha256sum --check
kubectl apply --server-side -f "$WORK/application-crd.yaml"
# Right after a server-side apply the CRD can still have no status.conditions, and kubectl wait
# then fails at once ("accessor error: <nil>") instead of waiting; wait for the list to exist first.
for _ in $(seq 1 30); do
  [ -n "$(kubectl get crd/applications.argoproj.io -o jsonpath='{.status.conditions}')" ] && break
  sleep 2
done
kubectl wait --for condition=established --timeout=60s crd/applications.argoproj.io

for ns in "$CONTROL_NS" "$RUNTIME_NS"; do
  kubectl create namespace "$ns" --dry-run=client -o yaml | kubectl apply -f -
done

echo "Applying the root and child Applications"
kubectl apply -f "$OUT/argocd/root.yaml"
kubectl apply -f "$OUT/argocd/apps/"
expected=$(( $(find "$OUT/argocd/apps" -name '*.yaml' | wc -l) + 1 ))
found=$(kubectl get applications.argoproj.io -n "$CONTROL_NS" --no-headers | wc -l)
if [[ "$found" -ne "$expected" ]]; then
  echo "Expected $expected Applications in $CONTROL_NS, found $found" >&2
  exit 1
fi

echo "Server-side dry run of every rendered chart object in $RUNTIME_NS"
for values in "$OUT"/*.values.yaml; do
  name=$(field "$values" name)
  helm template "$name" "$ROOT/charts/arkaa-runtime" -f "$values" --namespace "$RUNTIME_NS" \
    | kubectl apply --dry-run=server -n "$RUNTIME_NS" -f -
done
helm template arkaa-web "$ROOT/charts/arkaa-web" -f "$OUT/web/shell.values.yaml" --namespace "$RUNTIME_NS" \
  | kubectl apply --dry-run=server -n "$RUNTIME_NS" -f -

echo "kind install of $MANIFEST: $found Applications applied, chart objects accepted by the API server"
