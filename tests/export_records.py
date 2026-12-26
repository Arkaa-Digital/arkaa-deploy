"""Export records on the integration stack (DEP-020).

After tests/integration_smoke.py, checks in the database that each export it was served left
the ids of the records it returned under its export id, in the serving service's own access
record (CORE-049), and that an export id the services refused left nothing.

Usage: python tests/export_records.py <folder of the smoke run>
Reads <folder>/exports.json and asks PostgreSQL of compose/dev.yml through docker compose
(run from the repository root, after scripts/kind-integration.sh up).
"""

import json
import subprocess
import sys
import uuid
from pathlib import Path

# Where each serving service records an export page (ids only, no row data).
TABLES = {
    "FACILITY": "organisation_service.organisation_access",
    "PATIENT": "patient_service.patient_access",
    "USER": "auth_service.user_access",
}


def count_query(entity, export_id):
    table = TABLES.get(entity)
    if table is None:
        raise ValueError(f"No access record known for {entity}")
    checked = str(uuid.UUID(export_id))  # only a well-formed UUID reaches the query
    return f"SELECT count(*) FROM {table} WHERE export_id = '{checked}'"


def check(path, run):
    exports = json.loads(Path(path).read_text())
    problems = []
    for entity, export_id in exports.get("served", {}).items():
        if int(run(count_query(entity, export_id))) < 1:
            problems.append(f"{entity} export {export_id} was served but nothing is recorded under it")
    for entity, export_id in exports.get("refused", {}).items():
        if int(run(count_query(entity, export_id))) != 0:
            problems.append(f"{entity} export {export_id} was refused but has a record")
    return problems


def psql(sql):
    answer = subprocess.run(
        ["docker", "compose", "--env-file", ".env", "-f", "compose/dev.yml", "exec", "-T",
         "postgres", "sh", "-c", 'psql -X -At -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d arkaa -c "$1"',
         "sh", sql],
        check=True,
        capture_output=True,
        text=True,
    )
    return answer.stdout.strip()


def main(folder):
    path = Path(folder) / "exports.json"
    if not path.exists():
        print("::warning title=Export records::No exports were served in this run; DEP-020 stays open")
        return 0
    problems = check(path, psql)
    for problem in problems:
        print(f"Export records: {problem}", file=sys.stderr)
    if not problems:
        print("Export records: every served export is recorded under its export id; refused ids left nothing")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "build/integration"))
