#!/usr/bin/env bash
# Checks scripts/create-audit-partitions.sh against a PostgreSQL server reachable
# through the standard PG* variables as a user that may create databases and roles.
set -euo pipefail

root=$(cd -- "$(dirname -- "$0")/.." && pwd)
script="$root/scripts/create-audit-partitions.sh"
database=audit_partitions_test
runtime=audit_runtime_test
runtime_password=dev-only-password

psql -X -q -v ON_ERROR_STOP=1 -d postgres <<SQL
DROP DATABASE IF EXISTS $database;
DROP ROLE IF EXISTS $runtime;
CREATE DATABASE $database;
CREATE ROLE $runtime LOGIN PASSWORD '$runtime_password';
SQL
export PGDATABASE=$database
# The pinned platform migrations, applied the way the platform's Flyway run applies them.
migrations="$root/tests/fixtures/audit-partitions/platform"
(cd "$migrations" && sha256sum --check --quiet SHA256SUMS)
psql -X -q -v ON_ERROR_STOP=1 -c 'CREATE SCHEMA audit_service'
for migration in V202612060000__create_tenant_rls_helper.sql V202612060010__create_audit_log.sql; do
  PGOPTIONS='-c search_path=audit_service' psql -X -q -v ON_ERROR_STOP=1 -1 -f "$migrations/$migration"
done
psql -X -q -v ON_ERROR_STOP=1 -c "GRANT USAGE ON SCHEMA audit_service TO $runtime"

partitions() {
  psql -X -At -c "SELECT string_agg(c.relname, ',' ORDER BY c.relname)
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'audit_service.audit_log'::regclass"
}
months() {
  python3 - "$1" "$2" <<'PY'
import sys
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
names = []
for offset in range(int(sys.argv[1]), int(sys.argv[2]) + 1):
    year, month = divmod(now.month - 1 + offset, 12)
    names.append(f"audit_log_{now.year + year}_{month + 1:02d}")
print(",".join(names))
PY
}
# The migration itself creates last month through 12 months ahead.
expected=$(months -1 12)
test "$(partitions)" = "$expected"
# Simulate a database migrated a year ago: only last month and this month remain.
for name in $(months 1 12 | tr , ' '); do
  psql -X -q -v ON_ERROR_STOP=1 -c "DROP TABLE audit_service.$name"
done
test "$(partitions)" = "$(months -1 0)"

# Creates the current month and the next 12.
"$script"
test "$(partitions)" = "$expected"

# Idempotent.
"$script"
test "$(partitions)" = "$expected"

# Rejects a bad horizon without touching the database.
if "$script" 0 2>/dev/null || "$script" abc 2>/dev/null || "$script" 61 2>/dev/null; then
  echo 'An invalid horizon was accepted' >&2
  exit 1
fi

# Refuses the runtime role, which holds no DDL rights.
if output=$(PGUSER=$runtime PGPASSWORD=$runtime_password "$script" 2>&1); then
  echo 'The runtime role was accepted' >&2
  exit 1
fi
grep -Fq 'cannot create tables in audit_service' <<<"$output"
if PGUSER=$runtime PGPASSWORD=$runtime_password psql -X -q -c \
  'CREATE TABLE audit_service.runtime_probe (id int)' 2>/dev/null; then
  echo 'The runtime role could create a table' >&2
  exit 1
fi
test "$(partitions)" = "$expected"

psql -X -q -d postgres -c "DROP DATABASE $database" -c "DROP ROLE $runtime"
echo 'Audit partition step checks passed'
