"""Evidence tests: receipt-time completeness is not retrospective completeness."""

import json
import unittest
from pathlib import Path

from research.audit import utc_time
from research.observed_precipitation_study import amount, window

ROOT = Path(__file__).resolve().parents[1]
REPORT = json.loads(
    (ROOT / "research/observed-precipitation-inventory.json").read_text()
)
CASES = json.loads(
    (ROOT / "tests/fixtures/observed-precipitation-evidence.json").read_text()
)


class ObservedRainTests(unittest.TestCase):
    def test_complete_captured_windows_use_only_already_received_data(self):
        found = 0
        for label, case in CASES.items():
            if not label.startswith("match_at_receipt"):
                continue
            found += 1
            rows = case["details_at_receipt"]
            self.assertEqual(len(rows), 6)
            for detail in rows:
                self.assertLessEqual(
                    utc_time(detail["source"]["received_utc"]),
                    utc_time(case["latest_source"]["received_utc"]),
                )
            self.assertAlmostEqual(
                sum(amount(d["row"]) for d in rows), amount(case["latest"])
            )
        self.assertGreater(found, 0)

    def test_receipt_time_and_retrospective_counts_are_distinct(self):
        stations = REPORT["stations"]
        self.assertEqual(
            sum(s.get("match_at_receipt", 0) for s in stations.values()), 133
        )
        self.assertEqual(
            sum(s.get("only_complete_later", 0) for s in stations.values()), 208
        )
        self.assertEqual(
            sum(s.get("retrospective_matching_polls", 0) for s in stations.values()),
            341,
        )

    def test_official_amount_missing_does_not_admit_counter(self):
        fields = REPORT["official_fields"]
        self.assertEqual(fields["official_10min:r:null_or_invalid"], 85982)
        self.assertNotIn("official_10min:r:number", fields)
        self.assertEqual(fields["official_10min:r_raw:number"], 46713)
        self.assertIsNone(amount({"r": None, "r_raw": 342.6}, "r"))

    def test_missing_and_non_numeric_detail_is_not_zero(self):
        for value in (None, True, "0", -1, float("nan"), float("inf")):
            details = {i * 600: ({"precipitation": 0}, {}) for i in range(6)}
            details[1200] = ({"precipitation": value}, {})
            self.assertIsNone(window(details, 3000)[0])
        self.assertEqual(
            window({i * 600: ({"precipitation": 0}, {}) for i in range(6)}, 3000)[0], 0
        )

    def test_incomplete_captured_window_remains_unknown(self):
        case = CASES["incomplete_at_receipt:wet"]
        details = {
            utc_time(d["row"]["observationTime"]).timestamp(): (d["row"], d["source"])
            for d in case["details_at_receipt"]
            if d
        }
        self.assertIsNone(
            window(details, utc_time(case["latest"]["observationTime"]).timestamp())[0]
        )
