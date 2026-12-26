"""Unit test for tests/export_records.py (DEP-020): the check that each export the smoke made
left the ids of the records it served under its export id, in the serving service's own
access record, and nothing for an export id that was refused."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import export_records  # noqa: E402

FACILITY = "0190a000-0000-7000-8000-0000000000f1"
PATIENT = "0190a000-0000-7000-8000-0000000000f2"
REFUSED = "0190a000-0000-7000-8000-0000000000f3"


def runner(rows):
    """Stands in for psql: answers the count the query asks for, by export id."""
    asked = []

    def run(sql):
        asked.append(sql)
        for export_id, count in rows.items():
            if f"'{export_id}'" in sql:
                return str(count)
        return "0"

    run.asked = asked
    return run


class ExportRecords(unittest.TestCase):
    def check(self, exports, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "exports.json"
            path.write_text(json.dumps(exports))
            run = runner(rows)
            return export_records.check(path, run), run.asked

    def test_each_served_export_is_recorded_by_its_service(self):
        problems, asked = self.check(
            {"served": {"FACILITY": FACILITY, "PATIENT": PATIENT}, "refused": {"FACILITY": REFUSED}},
            {FACILITY: 1, PATIENT: 1},
        )
        self.assertEqual(problems, [])
        self.assertTrue(any("organisation_service.organisation_access" in q for q in asked))
        self.assertTrue(any("patient_service.patient_access" in q for q in asked))

    def test_a_served_export_without_a_record_fails(self):
        problems, _ = self.check({"served": {"PATIENT": PATIENT}, "refused": {}}, {})
        self.assertEqual(len(problems), 1)
        self.assertIn("PATIENT", problems[0])

    def test_a_refused_export_id_with_a_record_fails(self):
        problems, _ = self.check(
            {"served": {"FACILITY": FACILITY}, "refused": {"FACILITY": REFUSED}},
            {FACILITY: 1, REFUSED: 1},
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("refused", problems[0])

    def test_only_uuids_reach_the_query(self):
        with self.assertRaises(ValueError):
            self.check({"served": {"FACILITY": "x' OR '1'='1"}, "refused": {}}, {})

    def test_an_unknown_entity_is_refused(self):
        with self.assertRaises(ValueError):
            self.check({"served": {"BED": FACILITY}, "refused": {}}, {})


if __name__ == "__main__":
    unittest.main()
