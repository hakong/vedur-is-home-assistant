"""Wind evidence and analysis regressions; not acceptance tests for new HA sensors."""

import csv
import json
import unittest
from datetime import datetime
from pathlib import Path

from research.moisture_study import FieldStudy, field_result
from research.wind_study import EXCERPT_FIELDS, contexts, response_problem

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/wind-evidence.json").read_text())


def receipt(example):
    return {
        "id": example["request_id"],
        "url": example["url"],
        "finished": datetime.fromisoformat(example["received_utc"]).timestamp(),
        "blob_sha256": example["body_sha256"],
    }


class CapturedWindTests(unittest.TestCase):
    def test_gust_period_is_not_the_hourly_product_period(self):
        ten, _, hour, _ = EVIDENCE["parameter_definitions"]
        self.assertEqual(ten["fields"]["f"], "Wind speed (10-min average), m/s")
        self.assertEqual(
            ten["fields"]["fg"], "Wind gust (highest 3-sec value over 10 min), m/s"
        )
        self.assertEqual(
            hour["fields"]["fg"],
            "Wind gust (highest 3-sec value during past hour), m/s",
        )
        self.assertIn("360 = North", ten["fields"]["d"])

    def test_calm_label_does_not_mean_zero_speed(self):
        row = EVIDENCE["examples"]["pilot:zero_direction_positive_mean"][0]["row"]
        self.assertEqual(
            (row["station"], row["f"], row["fg"], row["d"], row["d_txt"]),
            (1474, 1.4, 2.4, 0, "Calm"),
        )
        self.assertIn("zero_direction_positive_mean", contexts(row))
        strongest = EVIDENCE["examples"]["maximum_speed_at_zero_direction"][0]["row"]
        self.assertEqual(strongest["f"], 14.2)
        self.assertEqual(strongest["d_txt"], "Calm")
        self.assertEqual(EVIDENCE["text_when_direction_zero"], {'"Calm"': 767})

    def test_zero_mean_can_have_nonzero_bearing_and_gust(self):
        row = EVIDENCE["examples"]["pilot:nonzero_direction_with_zero_mean"][0]["row"]
        self.assertEqual(
            (row["f"], row["fg"], row["d"], row["d_txt"]), (0, 0.3, 199, "SSW")
        )
        self.assertIn("zero_mean_positive_gust", contexts(row))
        self.assertIn("nonzero_direction_with_zero_mean", contexts(row))
        self.assertEqual(EVIDENCE["examples"]["direction_360"][0]["row"]["d_txt"], "N")

    def test_late_fields_preserve_wind_excerpt_and_timestamp(self):
        for key in ("f", "fg", "d"):
            before, after = EVIDENCE["examples"][f"{key}:null_to_numeric"]
            self.assertEqual(before["row"]["time"], after["row"]["time"])
            item = FieldStudy(key, EXCERPT_FIELDS)
            item.add(before["row"], receipt(before))
            event, _, current = item.add(after["row"], receipt(after))
            self.assertEqual(event, "null_to_numeric")
            self.assertEqual(current["row"][key], after["row"][key])
            self.assertEqual(current["row"]["d_txt"], "SE")
            self.assertEqual(item.counts, {"null": 1, "numeric": 1})

    def test_gust_is_not_inferred_from_mean_availability(self):
        row = EVIDENCE["examples"]["gust_without_mean"][0]["row"]
        self.assertIsNone(row["f"])
        self.assertEqual(row["fg"], 0)
        self.assertIn("gust_without_mean", contexts(row))

    def test_inventory_accounts_for_every_poll_and_station(self):
        with (ROOT / "research/wind-inventory.csv").open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 36 * 3)
        self.assertEqual(
            {int(r["station"]) for r in rows}, set(EVIDENCE["station_ids"])
        )
        for row in rows:
            self.assertEqual(int(row["attempts"]), 3022)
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
            if row["station"] == "1474":
                self.assertEqual(int(row["numeric"]), 3021)
                self.assertEqual(int(row["distinct_numeric_times"]), 1493)
                self.assertEqual(int(row["age_ge_30min_polls"]), 22)
        coverage = {
            key: sum(int(r["numeric"]) > 0 for r in rows if r["field"] == key)
            for key in ("f", "fg", "d")
        }
        self.assertEqual(coverage, {"f": 26, "fg": 25, "d": 26})

    def test_every_example_has_reproducible_provenance(self):
        for cases in EVIDENCE["examples"].values():
            for case in cases:
                self.assertGreater(case["request_id"], 0)
                self.assertTrue(
                    case["url"].startswith(
                        "https://api.vedur.is/weather/observations/aws/10min/latest?"
                    )
                )
                self.assertEqual(len(bytes.fromhex(case["body_sha256"])), 32)
                self.assertIsNotNone(
                    datetime.fromisoformat(case["received_utc"]).tzinfo
                )


class SyntheticWindTests(unittest.TestCase):
    def test_invalid_and_missing_values_are_not_numeric_zero(self):
        for key in ("f", "fg", "d"):
            for value in (True, "0", "VRB", float("nan"), float("inf"), 10**1000):
                self.assertEqual(field_result({key: value}, key), "invalid")
            self.assertEqual(field_result({}, key), "absent")
            self.assertEqual(field_result({key: None}, key), "null")
            self.assertEqual(field_result({key: 0}, key), "numeric")

    def test_relationship_flags_never_change_values_or_invent_thresholds(self):
        row = {"f": 3, "fg": 2, "d": 361}
        self.assertEqual(contexts(row), ["direction_outside_range", "gust_below_mean"])
        self.assertEqual(row, {"f": 3, "fg": 2, "d": 361})
        self.assertEqual(
            contexts({"f": -1, "fg": -1, "d": -1}),
            ["negative_f", "negative_fg", "direction_outside_range"],
        )
        self.assertEqual(contexts({"f": 0.01, "fg": 0.2, "d": 90}), [])
        self.assertEqual(contexts({"d": 90}), ["direction_without_mean"])

    def test_same_time_revisions_and_withdrawal_are_counted(self):
        case = EVIDENCE["examples"]["pilot_row"][0]
        for key in ("f", "fg", "d"):
            item = FieldStudy(key, EXCERPT_FIELDS)
            for value in (1, 1, 2, None, 3):
                item.add(dict(case["row"], **{key: value}), receipt(case))
            self.assertEqual(
                item.transitions,
                {
                    "numeric_revision": 1,
                    "numeric_to_null": 1,
                    "null_to_numeric": 1,
                },
            )
            self.assertEqual(len(item.numeric_times), 1)

    def test_response_failures_do_not_become_empty_observations(self):
        request = {
            "error": None,
            "status": 200,
            "provider_status": None,
            "truncated": False,
            "parser_error": None,
        }
        self.assertIsNone(response_problem(request, []))
        for payload in (None, {"status": 500}, "", [None], [{"station": True}]):
            self.assertEqual(response_problem(request, payload), "invalid_response")
        for changes, expected in (
            ({"error": "timeout"}, "transport_error"),
            ({"status": 503}, "http_503"),
            ({"provider_status": 404}, "provider_404"),
            ({"truncated": True}, "invalid_response"),
        ):
            self.assertEqual(response_problem(dict(request, **changes), []), expected)

    def test_age_reports_source_time_not_receipt_time(self):
        case = EVIDENCE["examples"]["pilot_row"][0]
        item = FieldStudy("f", EXCERPT_FIELDS)
        for stamp in ("2026-11-02T22:50:00", "2026-11-01T20:50:00", "2026-11-01"):
            item.add(dict(case["row"], time=stamp), receipt(case))
        result = item.summary(1474)
        self.assertEqual(result["future_polls"], 1)
        self.assertEqual(result["age_ge_30min_polls"], 1)
        self.assertEqual(result["invalid_time"], 1)
