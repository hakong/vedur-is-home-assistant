"""Distinguish forecast payload changes, invalid intervals and polling gaps."""

import unittest
from copy import deepcopy

from research.parallel_forecasts import METRIC_UNITS, chart_rows, classify
from research.rain_comparison import epoch


class ParallelForecastTests(unittest.TestCase):
    def setUp(self):
        self.raw = chart_rows(
            {
                "today": [
                    {
                        "time": f"2026-11-27T{hour}:00:00",
                        "model": model,
                        "pressure": 982,
                        "temperature": 5,
                        "windSpeed": 4,
                        "windDirection": 200,
                        "icon": "Cloudy",
                        "precipitation": 0,
                    }
                    for hour, model in (("09", "ig"), ("10", "ig"), ("11", "ecm"))
                ],
                "nextDays": [],
            }
        )
        self.started = epoch("2026-11-27T09:35:00")
        self.finished = self.started + 1
        self.checked = self.started - 600
        self.item = {
            "stable": True,
            "has_current_fields": False,
            "state": "unknown",
            "error": None,
            "attrs": {
                **METRIC_UNITS,
                "forecast_station_id": 1474,
                "source": "gottvedur_highchart",
                "data_kind": "forecast_only",
                "data_status": "available",
                "last_successful_check": "2026-11-27T09:25:00",
                "content_changed_at": "2026-11-27T08:00:00",
            },
            "forecast": [
                {
                    "datetime": f"2026-11-27T{hour}:00:00+00:00",
                    "condition": "cloudy",
                    "temperature": 5,
                    "pressure": 982,
                    "wind_speed": 4,
                    "wind_bearing": 200,
                }
                for hour in ("10", "11")
            ],
        }
        self.item["forecast"][0]["precipitation"] = 0

    def check(self, *receipts):
        return classify(
            self.item,
            "1474",
            [(t, i, self.raw) for i, t in enumerate(receipts)],
            receipts,
            self.started,
            self.finished,
        )

    def test_matches_full_payload_and_distinguishes_a_later_capture(self):
        self.assertEqual(
            self.check(self.checked - 1), ("matched_by_check", {"points": 2})
        )
        self.assertEqual(
            self.check(self.checked + 8), ("matched_later_poll", {"points": 2})
        )
        self.assertEqual(self.check(self.checked - 3600)[0], "no_nearby_capture")

    def test_does_not_invent_rain_at_model_boundary_or_missing_humidity(self):
        for key in ("precipitation", "humidity"):
            with self.subTest(field=key):
                self.item["forecast"][1][key] = 0
                result, evidence = self.check(self.checked)
                self.assertEqual(result, "unmatched_chart_version")
                self.assertEqual(
                    evidence["candidate_differences"][0]["fields"], {key: 1}
                )
                self.item["forecast"][1].pop(key)

    def test_pressure_and_all_hourly_points_are_checked(self):
        self.item["forecast"][0]["pressure"] = 981
        self.assertEqual(
            self.check(self.checked)[1]["candidate_differences"][0]["fields"],
            {"pressure": 1},
        )
        self.item["forecast"].pop()
        self.assertEqual(
            self.check(self.checked)[1]["candidate_differences"],
            {0: {"reason": "different_hourly_prefix"}},
        )

    def test_precipitation_omission_at_chart_boundary_is_not_an_exact_match(self):
        self.item["forecast"][0].pop("precipitation")
        result, evidence = self.check(self.checked)
        self.assertEqual(result, "unverified_first_interval")
        self.assertNotIn("points", evidence)
        self.assertEqual(
            evidence["candidate_differences"][0]["first"],
            {
                "field": "precipitation",
                "datetime": "2026-11-27T10:00:00+00:00",
                "shown": None,
                "expected": 0,
            },
        )
        del self.raw[min(self.raw)]
        self.assertEqual(self.check(self.checked), ("matched_by_check", {"points": 2}))

    def test_a_second_mismatch_rules_out_an_isolated_boundary_omission(self):
        self.item["forecast"][0].pop("precipitation")
        self.item["forecast"][1]["temperature"] = 7
        result, evidence = self.check(self.checked)
        self.assertEqual(result, "unmatched_chart_version")
        self.assertEqual(
            evidence["candidate_differences"][0]["fields"],
            {"precipitation": 1, "temperature": 1},
        )

    def test_expiry_and_capture_race_are_reported_separately(self):
        self.item["attrs"]["content_changed_at"] = "2026-11-27T05:30:00"
        self.assertEqual(self.check(self.checked)[0], "returned_past_expiry")
        self.item["stable"] = False
        self.assertEqual(self.check(self.checked)[0], "changed_during_capture")

    def test_conflicting_rows_do_not_become_comparison_evidence(self):
        first = next(iter(self.raw.values()))
        second = deepcopy(first)
        second["pressure"] = 1000
        self.assertFalse(chart_rows({"today": [first], "nextDays": [second]}))
