#!/usr/bin/env bash
# Creates .env from .env.example when it is missing and gives every empty generated secret its own
# random value (CORE-045): the example ships no working credential, so each stack has its own.
set -euo pipefail

cd "$(dirname "$0")/.."
[ -f .env ] || cp .env.example .env
for name in ARKAA_PATIENT_SERVICE_SECRET; do
  grep -q "^$name=[^[:space:]#]" .env && continue
  value=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
  if grep -q "^$name=" .env; then
    sed "s/^$name=.*/$name=$value/" .env >.env.tmp && mv .env.tmp .env
  else
    printf '%s=%s\n' "$name" "$value" >>.env
  fi
done
