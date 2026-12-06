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
psql -X -q -v ON_ERROR_STOP=1 -f "$root/tests/fixtures/audit-partitions/audit-schema.sql"
psql -X -q -v ON_ERROR_STOP=1 -c "GRANT USAGE ON SCHEMA auditservice TO $runtime"

partitions() {
  psql -X -At -c "SELECT string_agg(c.relname, ',' ORDER BY c.relname)
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = 'auditservice.audit_log'::regclass"
}
expected=$(python3 - <<'PY'
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
names = []
for offset in range(13):
    year, month = divmod(now.month - 1 + offset, 12)
    names.append(f"audit_log_{now.year + year}_{month + 1:02d}")
print(",".join(names))
PY
)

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
grep -Fq 'cannot create tables in auditservice' <<<"$output"
if PGUSER=$runtime PGPASSWORD=$runtime_password psql -X -q -c \
  'CREATE TABLE auditservice.runtime_probe (id int)' 2>/dev/null; then
  echo 'The runtime role could create a table' >&2
  exit 1
fi
test "$(partitions)" = "$expected"

psql -X -q -d postgres -c "DROP DATABASE $database" -c "DROP ROLE $runtime"
echo 'Audit partition step checks passed'
