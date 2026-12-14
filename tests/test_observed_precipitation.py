"""Evidence tests: receipt-time completeness is not retrospective completeness."""

import json
import unittest
from pathlib import Path

from research.audit import utc_time
from research.observed_precipitation_study import amount, window
from research.rain_comparison import iso
from research.replay_official_hourly_rain import as_of, official_amount, website_amount

ROOT = Path(__file__).resolve().parents[1]
REPORT = json.loads(
    (ROOT / "research/observed-precipitation-inventory.json").read_text()
)
CASES = json.loads(
    (ROOT / "tests/fixtures/observed-precipitation-evidence.json").read_text()
)


class ObservedRainTests(unittest.TestCase):
    def test_hourly_reading_needs_the_exact_finished_hour_and_six_measurements(self):
        end = 3600
        sample = {"time": iso(end), "r": 0, "count_measurements": 6}
        self.assertEqual(official_amount(sample, end, end + 1200), (0, "amount"))
        self.assertEqual(
            official_amount(sample, end, end - 1), (None, "future_or_invalid_hour")
        )
        self.assertEqual(
            official_amount(sample, 0, end), (None, "different_hour")
        )
        for count in (None, 5, 7, "6"):
            self.assertEqual(
                official_amount({**sample, "count_measurements": count}, end, end),
                (None, "incomplete_count"),
            )
        for value in (None, True, "0", -0.1):
            self.assertEqual(
                official_amount({**sample, "r": value}, end, end),
                (None, "missing_amount"),
            )

    def test_replay_does_not_read_a_later_reply_or_keep_a_withdrawn_hour(self):
        first = (4100, 1, 0.2, "amount")
        revised = (4800, 2, None, "missing_amount")
        self.assertIsNone(as_of([first, revised], 4000))
        self.assertEqual(as_of([first, revised], 4200), first)
        self.assertEqual(as_of([first, revised], 4800), revised)

    def test_website_fallback_requires_six_same_station_rows_and_gauge_evidence(self):
        rows = [
            {"station": 2693, "observationTime": iso(3600 - i * 600), "precipitation": 0}
            for i in range(6)
        ]
        self.assertEqual(website_amount(rows[:-1], 2693, 3600), (None, "incomplete"))
        self.assertEqual(
            website_amount(rows, 2693, 3600), (None, "zero_without_gauge_counter")
        )
        rows[0]["accumulatedPrecipitation"] = 0
        self.assertEqual(website_amount(rows, 2693, 3600), (0, "amount"))
        self.assertEqual(website_amount(rows, 1470, 3600), (None, "invalid_rows"))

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
