"""Export records on the integration stack (DEP-020).

After tests/integration_smoke.py, checks in the database that each export it was served left
exactly the ids of the records the page returned under its export id, in the serving service's own
access record (CORE-049), and that an export id the services refused left nothing.

Usage: python tests/export_records.py <folder of the smoke run> [--require]
Reads <folder>/exports.json and asks PostgreSQL of compose/dev.yml through docker compose
(run from the repository root, after scripts/kind-integration.sh up). With --require, a run
without served and refused evidence for every entity in TABLES fails instead of warning.
"""

import json
import subprocess
import sys
import uuid
from pathlib import Path

# Where each serving service records an export page (ids only, no row data).
TABLES = {
    "FACILITY": ("organisation_service.organisation_access", "record_ids"),
    "PATIENT": ("patient_service.patient_access", "patient_ids"),
    "USER": ("auth_service.user_access", "record_ids"),
}


def _table(entity):
    if entity not in TABLES:
        raise ValueError(f"No access record known for {entity}")
    return TABLES[entity]


def count_query(entity, export_id):
    table, _ = _table(entity)
    checked = str(uuid.UUID(export_id))  # only a well-formed UUID reaches the query
    return f"SELECT count(*) FROM {table} WHERE export_id = '{checked}'"


def ids_query(entity, export_id):
    table, column = _table(entity)
    checked = str(uuid.UUID(export_id))
    return (
        # The access tables have their own id column, so the unnested ids get another name.
        f"SELECT coalesce(string_agg(DISTINCT served.record_id::text, ',' "
        f"ORDER BY served.record_id::text), '') "
        f"FROM {table} AS access, unnest(access.{column}) AS served(record_id) "
        f"WHERE access.export_id = '{checked}'"
    )


def check(path, run, required=()):
    exports = json.loads(Path(path).read_text())
    problems = []
    served = exports.get("served", {})
    refused = exports.get("refused", {})
    for entity in required:
        if entity not in served or entity not in refused:
            problems.append(f"{entity} export was not exercised in this run")
    for entity, export in served.items():
        export_id = export["exportId"]
        expected = sorted(str(uuid.UUID(i)) for i in export["ids"])
        if int(run(count_query(entity, export_id))) < 1:
            problems.append(f"{entity} export {export_id} was served but nothing is recorded under it")
            continue
        answer = run(ids_query(entity, export_id))
        recorded = sorted(answer.split(",")) if answer else []
        if recorded != expected:
            problems.append(
                f"{entity} export {export_id} recorded {len(recorded)} ids, not the {len(expected)} served"
            )
    for entity, export_id in refused.items():
        if int(run(count_query(entity, export_id))) != 0:
            problems.append(f"{entity} export {export_id} was refused but has a record")
    return problems


def psql(sql):
    answer = subprocess.run(
        ["docker", "compose", "--env-file", ".env", "-f", "compose/dev.yml", "exec", "-T",
         "postgres", "sh", "-c", 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d arkaa -c "$1"',
         "sh", sql],
        capture_output=True,
        text=True,
    )
    if answer.returncode != 0:
        # The database's own message, so a failed check says why.
        raise RuntimeError(f"psql failed: {answer.stderr.strip()}")
    return answer.stdout.strip()


def main(folder, require=False):
    path = Path(folder) / "exports.json"
    if not path.exists():
        if require:
            print("Export records: no exports were served in this run", file=sys.stderr)
            return 1
        print("::warning title=Export records::No exports were served in this run; DEP-020 stays open")
        return 0
    problems = check(path, psql, tuple(TABLES) if require else ())
    for problem in problems:
        print(f"Export records: {problem}", file=sys.stderr)
    if not problems:
        print("Export records: every served export is recorded under its export id; refused ids left nothing")
    return 1 if problems else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--require"]
    sys.exit(main(args[0] if args else "build/integration", "--require" in sys.argv[1:]))
