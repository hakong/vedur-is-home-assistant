"""Forecast evidence and adversarial audit checks; not runtime HA acceptance."""

import copy
import json
import unittest
from datetime import UTC
from itertools import pairwise
from pathlib import Path

from research.forecast_page_evidence import PageData
from research.forecast_study import inspect_chart, timestamp, value_kind

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = json.loads((ROOT / "tests/fixtures/forecast-evidence.json").read_text())[
    "examples"
]
REPORT = json.loads((ROOT / "research/forecast-inventory.json").read_text())
PAGE = json.loads((ROOT / "tests/fixtures/forecast-page-evidence.json").read_text())


class ForecastEvidenceTests(unittest.TestCase):
    def test_original_overlap_is_one_point_not_two_hours_of_rain(self):
        source = EVIDENCE["overlap"]
        rows, issues = inspect_chart(source["rows"])
        self.assertEqual(len(rows), 1)
        self.assertEqual(issues, {"identical_overlap": 1})
        self.assertEqual(next(iter(rows.values()))["precipitation"], 0)
        self.assertEqual(source["request_id"], 47)

    def test_model_boundary_does_not_supply_hourly_resolution_or_humidity(self):
        first, second = EVIDENCE["model_boundary"]["rows"]["nextDays"]
        self.assertEqual(first["model"], "ig")
        self.assertEqual(second["model"], "ecm-is")
        self.assertEqual(
            (timestamp(second["time"]) - timestamp(first["time"])).total_seconds(),
            10800,
        )
        self.assertEqual(first["humidity"], 88)
        self.assertEqual(value_kind(second, "humidity"), "null")
        self.assertEqual(second["temperature"], 5)

    def test_same_model_time_is_not_an_immutable_run_key(self):
        before, after = EVIDENCE["same_model_revision"]
        self.assertEqual(before["row"]["time"], after["row"]["time"])
        self.assertEqual(before["row"]["model"], after["row"]["model"])
        self.assertEqual(before["row"]["icon"], "LightRain")
        self.assertEqual(after["row"]["icon"], "Overcast")
        self.assertNotEqual(before["body_sha256"], after["body_sha256"])

    def test_explicit_night_and_zero_rain_do_not_need_inferred_conditions(self):
        night = EVIDENCE["clear_night"]["rows"]["point"][0]
        self.assertEqual(night["icon"], "ClearSkyNight")
        rain = EVIDENCE["rain_icon_zero_amount"]["rows"]["point"][0]
        self.assertEqual(rain["icon"], "LightRain")
        self.assertEqual(rain["precipitation"], 0)

    def test_sentinel_direction_is_not_north_or_modulo_360(self):
        row = EVIDENCE["suspect_windDirection"]["rows"]["point"][0]
        self.assertEqual(row["windDirection"], -99)
        self.assertEqual(row["windSpeed"], 0)
        self.assertGreater(REPORT["counts"]["suspect_windDirection"], 0)

    def test_empty_and_sparse_other_products_are_not_filled(self):
        empty = EVIDENCE["empty"]
        self.assertEqual(empty["requested_station_id"], 3470)
        self.assertEqual(empty["series_lengths"], {"today": 0, "nextDays": 0})
        batch = EVIDENCE["gott_forecastStations"]["excerpt"]
        times = [timestamp(row["time"]) for row in batch["hourlyForecasts"]]
        self.assertTrue(any((b - a).total_seconds() > 3600 for a, b in pairwise(times)))
        self.assertTrue(
            all("highestTemperature" not in row for row in batch["nextDaysForecasts"])
        )

    def test_evidence_links_original_public_responses(self):
        for value in EVIDENCE.values():
            for case in value if isinstance(value, list) else [value]:
                self.assertEqual(len(case["body_sha256"]), 64)
                self.assertTrue(case["url"].startswith("https://"))
                self.assertGreater(case["request_id"], 0)
                self.assertIsNotNone(timestamp(case["received_utc"]))

    def test_audit_accounts_for_all_stations_and_absent_probability_run_time(self):
        self.assertEqual(len(REPORT["stations"]), 40)
        self.assertEqual(REPORT["counts"]["polls"], 40320)
        self.assertEqual(set(REPORT["envelope_keys"]), {"today", "nextDays"})
        self.assertNotIn("forecastTime", REPORT["point_keys"])
        for stats in REPORT["stations"].values():
            self.assertEqual(
                sum(
                    stats.get(k, 0)
                    for k in (
                        "nonempty_response_polls",
                        "empty_response_polls",
                        "invalid_response_polls",
                        "transport_failure",
                        "http_or_capture_failure",
                    )
                ),
                stats["polls"],
            )
        for model in ("ig", "ecm-is"):
            self.assertEqual(
                set(REPORT["fields"][model + ":precipitationProbability"]), {"absent"}
            )
        self.assertEqual(REPORT["stations"]["3229"]["empty_response_polls"], 1008)

    def test_page_forecast_time_is_valid_time_not_issue_time(self):
        self.assertEqual(PAGE["sample_day_point_count"], 1)
        self.assertEqual(
            PAGE["sample_hour"]["forecastTime"], PAGE["chart_point"]["time"]
        )
        self.assertNotEqual(
            PAGE["sample_hour"]["forecastDate"], PAGE["sample_hour"]["forecastTime"]
        )
        self.assertEqual(
            PAGE["sample_hour"]["temperature"], PAGE["chart_point"]["temperature"]
        )
        self.assertEqual(PAGE["display_units"]["wind"], "Wind [m/s]")
        self.assertEqual(
            PAGE["precipitation_unit_labels"], {"mm/hr": "mm/hr", "mm/3hr": "mm/3hr"}
        )


class ForecastSyntheticAuditTests(unittest.TestCase):
    def setUp(self):
        self.payload = copy.deepcopy(EVIDENCE["overlap"]["rows"])

    def test_200_body_error_missing_array_and_null_array_are_not_empty_success(self):
        for payload in (
            {"status": 500},
            {"today": []},
            {"today": [], "nextDays": None},
            [],
        ):
            with (
                self.subTest(payload=payload),
                self.assertRaises((TypeError, ValueError)),
            ):
                inspect_chart(payload)
        self.assertEqual(inspect_chart({"today": [], "nextDays": []}), ({}, {}))

    def test_conflicting_overlap_is_detected_even_when_only_model_differs(self):
        for key, value in (("model", "different"), ("temperature", None)):
            payload = copy.deepcopy(self.payload)
            payload["nextDays"][0][key] = value
            _, issues = inspect_chart(payload)
            self.assertEqual(issues, {"conflicting_overlap": 1})

    def test_duplicate_inside_series_is_not_counted_as_cross_series_overlap(self):
        payload = {"today": self.payload["today"] * 2, "nextDays": []}
        self.assertEqual(inspect_chart(payload)[1], {"duplicate_time": 1})
        payload["today"] = [
            payload["today"][0],
            {**payload["today"][0], "temperature": 30},
        ]
        self.assertEqual(inspect_chart(payload)[1], {"conflicting_time": 1})

    def test_invalid_rows_and_order_are_visible_not_silently_sorted(self):
        row = self.payload["today"][0]
        payload = {
            "today": [
                row,
                {**row, "time": "2026-11-01T23:00:00"},
                None,
                {"time": "2026-11-02"},
            ],
            "nextDays": [],
        }
        _, issues = inspect_chart(payload)
        self.assertEqual(
            issues, {"unordered_rows": 1, "invalid_row": 1, "invalid_time": 1}
        )

    def test_timestamp_offsets_and_naive_utc_convention(self):
        self.assertEqual(
            timestamp("2026-11-02T01:00:00+01:00"), timestamp("2026-11-02T00:00:00")
        )
        self.assertEqual(timestamp("2026-11-02T00:00:00Z").tzinfo, UTC)
        for value in (None, "", "2026-11-02", "not-a-time"):
            self.assertIsNone(timestamp(value))

    def test_missing_null_invalid_zero_are_separate(self):
        self.assertEqual(value_kind({}, "v"), "absent")
        self.assertEqual(value_kind({"v": None}, "v"), "null")
        self.assertEqual(value_kind({"v": 0}, "v"), "numeric")
        for value in (True, "0", float("nan"), float("inf"), 10**400):
            self.assertEqual(value_kind({"v": value}, "v"), "invalid")

    def test_page_reader_ignores_executable_scripts(self):
        parser = PageData()
        parser.feed(
            '<script>bad()</script><script id="__NEXT_DATA__" type="application/json">{"value":42}</script><script>more()</script>'
        )
        self.assertEqual(json.loads("".join(parser.parts)), {"value": 42})
