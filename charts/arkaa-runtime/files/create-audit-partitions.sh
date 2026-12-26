#!/usr/bin/env bash
# Creates monthly audit_log partitions for the current UTC month and the next
# MONTHS_AHEAD months (default 12). Run it with the migration credentials through
# the standard PG* variables; the runtime role never holds DDL rights.
set -euo pipefail

months_ahead=${1:-12}
if [[ ! $months_ahead =~ ^[1-9][0-9]?$ ]] || ((months_ahead > 60)); then
  echo 'Usage: create-audit-partitions.sh [MONTHS_AHEAD between 1 and 60]' >&2
  exit 2
fi

psql -X -q -v ON_ERROR_STOP=1 -v months_ahead="$months_ahead" <<'SQL'
SELECT set_config('arkaa.months_ahead', :'months_ahead', false) AS months_ahead \gset
DO $$
DECLARE
    month_offset integer;
    first_month date := date_trunc('month', now() AT TIME ZONE 'UTC')::date;
BEGIN
    IF NOT has_schema_privilege('audit_service', 'CREATE') THEN
        RAISE EXCEPTION 'The current role cannot create tables in audit_service. Use the migration credentials.';
    END IF;
    FOR month_offset IN 0..current_setting('arkaa.months_ahead')::integer LOOP
        CALL audit_service.create_month((first_month + make_interval(months => month_offset))::date);
    END LOOP;
END;
$$;
SQL
echo "Audit partitions present through $months_ahead months ahead"
