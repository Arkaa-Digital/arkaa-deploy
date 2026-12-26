#!/usr/bin/env bash
# Creates .env from .env.example when it is missing and gives every empty generated secret its own
# random value (CORE-045): the example ships no working credential, so each stack has its own. A value
# once published as a sample is replaced too, and .env stays readable by its owner only.
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
chmod 600 .env
for name in ARKAA_PATIENT_SERVICE_SECRET ARKAA_ORGANISATION_SERVICE_SECRET ARKAA_AUTH_SERVICE_SECRET; do
  if grep -q "^$name=[^[:space:]#]" .env && ! grep -qx "$name=arkaa-dev-patient-service-secret" .env; then
    continue
  fi
  value=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
  if grep -q "^$name=" .env; then
    (umask 077 && sed "s/^$name=.*/$name=$value/" .env >.env.tmp) && mv .env.tmp .env
  else
    printf '%s=%s\n' "$name" "$value" >>.env
  fi
done
