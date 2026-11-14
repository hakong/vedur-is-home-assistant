"""Captured pressure evidence, not proof of upstream meteorological accuracy."""

import csv
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/pressure-evidence.json").read_text())


class PressureEvidenceTests(unittest.TestCase):
    def test_pressure_reference_levels_and_periods_are_distinct(self):
        definitions = EVIDENCE["parameter_definitions"]
        self.assertEqual(
            definitions[0]["fields"],
            {
                "p": "Atmospheric pressure (at sea level), hPa",
                "ps": "Atmospheric pressure (1-min average at station level), hPa",
            },
        )
        self.assertIn("on the hour", definitions[2]["fields"]["p"])
        self.assertNotIn("1-min", definitions[0]["fields"]["p"])

    def test_pressure_excerpts_have_provenance(self):
        for cases in EVIDENCE["examples"].values():
            for case in cases:
                self.assertIn("/observations/aws/10min/latest?", case["url"])
                self.assertEqual(len(case["body_sha256"]), 64)
                self.assertIn("received_utc", case)
                self.assertGreater(case["request_id"], 0)

    def test_captured_late_pressure_and_missing_sea_level(self):
        before, after = EVIDENCE["examples"]["p:null_to_numeric"]
        self.assertEqual(before["row"]["time"], after["row"]["time"])
        self.assertIsNone(before["row"]["p"])
        self.assertEqual(after["row"]["p"], 1023.55)
        self.assertEqual(after["row"]["ps"], 1020.4)
        (station_only,) = EVIDENCE["examples"]["ps:without_p"]
        self.assertEqual(station_only["row"]["ps"], 950.0)
        self.assertIsNone(station_only["row"]["p"])

    def test_inventory_accounts_for_every_poll_without_filling_absence(self):
        with (ROOT / "research/pressure-inventory.csv").open() as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 72)
        self.assertEqual(EVIDENCE["polls"], 3022)
        for row in rows:
            self.assertEqual(
                sum(
                    int(row[key])
                    for key in (
                        "numeric",
                        "null",
                        "absent",
                        "invalid",
                        "invalid_time",
                        "omitted",
                        "duplicate_station",
                        "failed_response",
                    )
                ),
                3022,
            )
            if row["station"] == "31475":
                self.assertEqual(int(row["numeric"]), 0)
                self.assertEqual(int(row["null"]), 3021)
        self.assertEqual(EVIDENCE["quality_flag_poll_counts"], {})
