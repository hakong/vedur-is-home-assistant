"""Station admission evidence and independent product boundaries."""

import copy
import hashlib
import json
import unittest
from pathlib import Path

from research.station_admission import CANDIDATES, assess, row_for, same_fields

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/station-admission.json").read_text())
CATALOGUE = {
    s["station_id"]: s
    for s in json.loads((ROOT / "research/stations.json").read_text())
}


class AdmissionEvidenceTests(unittest.TestCase):
    def test_probe_matches_metadata_and_both_batches_with_intact_bodies(self):
        probe = EVIDENCE["probe"]
        self.assertEqual(set(probe["station_ids"]), set(CANDIDATES))
        self.assertEqual(
            assess(probe, CATALOGUE),
            {
                str(sid): {
                    "metadata_matches": True,
                    "matching_batches": ["before", "after"],
                }
                for sid in CANDIDATES
            },
        )
        records = [
            probe["before"],
            probe["after"],
            *probe["individual"].values(),
            *probe["metadata"].values(),
        ]
        self.assertEqual(len(records), 10)
        for record in records:
            self.assertEqual(record["http_status"], 200)
            self.assertEqual(
                hashlib.sha256(record["body"].encode()).hexdigest(),
                record["body_sha256"],
            )

    def test_missing_null_zero_and_boolean_are_not_parity(self):
        for a, b in (
            ({}, {"t": None}),
            ({"t": None}, {"t": 0}),
            ({"t": True}, {"t": 1}),
            ({"time": "old"}, {"time": "new"}),
        ):
            self.assertFalse(same_fields(a, b))
        self.assertTrue(same_fields({"t": 0.0}, {"t": 0.0}))

    def test_same_timestamp_disagreement_is_not_hidden(self):
        probe = copy.deepcopy(EVIDENCE["probe"])
        row = row_for(probe["individual"]["1470"], 1470)
        row["t"] += 1
        probe["individual"]["1470"]["body"] = json.dumps([row])
        self.assertEqual(assess(probe, CATALOGUE)["1470"]["matching_batches"], [])

    def test_failed_envelope_omission_duplicate_and_boolean_id_do_not_pass(self):
        for code, body in (
            (503, []),
            (200, {"status": 404}),
            (200, []),
            (200, [{"station": True}]),
            (200, [{"station": 1470}, {"station": 1470}]),
        ):
            with self.assertRaises(ValueError):
                row_for({"http_status": code, "body": json.dumps(body)}, 1470)

    def test_original_archive_rows_and_sparse_station_are_preserved(self):
        rows = {e["row"]["station"]: e for e in EVIDENCE["archive"]}
        self.assertEqual(set(rows), set(CANDIDATES))
        for sid, case in rows.items():
            self.assertEqual(case["request_id"], 1)
            self.assertEqual(len(case["body_sha256"]), 64)
            self.assertIn(f"station_id={sid}", case["url"])
        self.assertEqual(rows[4380]["row"]["t"], 7.23)
        self.assertTrue(
            all(
                rows[4380]["row"][key] is None
                for key in ("f", "fg", "d", "rh", "td", "p", "ps")
            )
        )
