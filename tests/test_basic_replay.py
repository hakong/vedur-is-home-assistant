"""Public archived station fixtures and complete replay accounting."""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/basic-observations.json").read_text())
REPORT = json.loads((ROOT / "research/basic-observations-replay.json").read_text())


class BasicEvidenceTests(unittest.TestCase):
    def test_four_stations_three_providers_and_provenance(self):
        rows = EVIDENCE["metadata"]["rows"]
        self.assertEqual({r["station"] for r in rows}, {1474, 31475, 3470, 3229})
        self.assertEqual(len({r["owner"] for r in rows}), 3)
        self.assertEqual(EVIDENCE["metadata"]["request_id"], 106)
        for case in EVIDENCE["examples"]:
            self.assertEqual(len(case["body_sha256"]), 64)
            self.assertIn("station_id=" + str(case["row"]["station"]), case["url"])
            self.assertEqual(
                set(case["row"]),
                {
                    "station",
                    "time",
                    "t",
                    "rh",
                    "td",
                    "f",
                    "fg",
                    "d",
                    "d_txt",
                    "p",
                    "ps",
                },
            )

    def test_replay_accounts_for_all_eight_fields_every_poll(self):
        self.assertEqual(REPORT["polls"], 3022)
        counts = REPORT["field_status_poll_counts"]
        self.assertEqual(len(counts), 32)
        for statuses in counts.values():
            self.assertEqual(sum(statuses.values()), 3022)
        self.assertEqual(
            counts["31475:sea_level_pressure"], {"missing": 3021, "error": 1}
        )
        self.assertEqual(counts["3229:wind_gust"], {"missing": 3021, "error": 1})
        self.assertEqual(counts["1474:temperature"]["stale"], 22)
        self.assertEqual(counts["1474:wind_direction"]["quality_rejected"], 70)
        self.assertEqual(counts["31475:humidity"]["quality_rejected"], 30)

    def test_captures_keep_original_station_and_late_field_values(self):
        cases = {
            c["request_id"]: c["row"]
            for c in EVIDENCE["examples"]
            if c["row"]["station"] == 3470
        }
        self.assertEqual(cases[1202]["time"], cases[1242]["time"])
        self.assertIsNone(cases[1202]["t"])
        self.assertEqual(cases[1242]["t"], 10.1)
        self.assertEqual(cases[1202]["f"], 5.92)
        self.assertEqual(cases[1242]["f"], 5.92)
