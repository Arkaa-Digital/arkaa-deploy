"""Unit test for tests/export_records.py (DEP-020): the check that each export the smoke made
left exactly the ids of the records it served under its export id, in the serving service's own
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
ROW_A = "0190a000-0000-7000-8000-00000000000a"
ROW_B = "0190a000-0000-7000-8000-00000000000b"


def runner(recorded):
    """Stands in for psql. `recorded` maps an export id to the ids stored under it (one row)."""
    asked = []

    def run(sql):
        asked.append(sql)
        for export_id, ids in recorded.items():
            if f"'{export_id}'" in sql:
                if sql.startswith("SELECT count(*)"):
                    return "1"
                return ",".join(sorted(ids))
        return "0" if sql.startswith("SELECT count(*)") else ""

    run.asked = asked
    return run


def served(export_id, *ids):
    return {"exportId": export_id, "ids": list(ids)}


class ExportRecords(unittest.TestCase):
    def check(self, exports, recorded, required=()):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "exports.json"
            path.write_text(json.dumps(exports))
            run = runner(recorded)
            return export_records.check(path, run, required), run.asked

    def test_each_served_export_records_exactly_the_ids_served(self):
        problems, asked = self.check(
            {
                "served": {"FACILITY": served(FACILITY, ROW_B, ROW_A), "PATIENT": served(PATIENT)},
                "refused": {"FACILITY": REFUSED},
            },
            {FACILITY: [ROW_A, ROW_B], PATIENT: []},
        )
        self.assertEqual(problems, [])
        self.assertTrue(any("organisation_service.organisation_access" in q for q in asked))
        self.assertTrue(any("unnest(access.patient_ids)" in q for q in asked))

    def test_a_served_export_without_a_record_fails(self):
        problems, _ = self.check({"served": {"PATIENT": served(PATIENT, ROW_A)}, "refused": {}}, {})
        self.assertEqual(len(problems), 1)
        self.assertIn("nothing is recorded", problems[0])

    def test_recorded_ids_that_differ_from_the_served_ids_fail(self):
        for stored in ([ROW_A], [ROW_A, ROW_B, PATIENT]):
            with self.subTest(stored=stored):
                problems, _ = self.check(
                    {"served": {"FACILITY": served(FACILITY, ROW_A, ROW_B)}, "refused": {}},
                    {FACILITY: stored},
                )
                self.assertEqual(len(problems), 1)
                self.assertIn("not the 2 served", problems[0])

    def test_a_refused_export_id_with_a_record_fails(self):
        problems, _ = self.check(
            {"served": {"FACILITY": served(FACILITY)}, "refused": {"FACILITY": REFUSED}},
            {FACILITY: [], REFUSED: []},
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("refused", problems[0])

    def test_required_evidence_missing_fails(self):
        problems, _ = self.check(
            {"served": {"FACILITY": served(FACILITY)}, "refused": {"FACILITY": REFUSED}},
            {FACILITY: []},
            required=("FACILITY", "USER"),
        )
        self.assertEqual(problems, ["USER export was not exercised in this run"])

    def test_a_missing_file_fails_only_when_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(export_records.main(tmp), 0)
            self.assertEqual(export_records.main(tmp, require=True), 1)

    def test_only_uuids_reach_the_query(self):
        with self.assertRaises(ValueError):
            self.check({"served": {"FACILITY": served("x' OR '1'='1")}, "refused": {}}, {})
        with self.assertRaises(ValueError):
            self.check({"served": {"FACILITY": served(FACILITY, "x')--")}, "refused": {}}, {})

    def test_an_unknown_entity_is_refused(self):
        with self.assertRaises(ValueError):
            self.check({"served": {"BED": served(FACILITY)}, "refused": {}}, {})


if __name__ == "__main__":
    unittest.main()
