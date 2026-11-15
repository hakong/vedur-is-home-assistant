"""Captured rain evidence and deliberately synthetic faults; no HA totals yet."""

import copy
import json
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from research.precipitation_forecast_study import amount_kind, page_comparison
from tests.test_forecast import HA_AVAILABLE, START, payload, synthetic

if HA_AVAILABLE:
    from custom_components.vedur_is.forecast import ForecastCache, parse_forecast

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads(
    (ROOT / "tests/fixtures/forecast-precipitation-evidence.json").read_text()
)
INVENTORY = json.loads(
    (ROOT / "research/forecast-precipitation-inventory.json").read_text()
)
PROVIDER = json.loads(
    (ROOT / "tests/fixtures/forecast-precipitation-provider.json").read_text()
)


class PrecipitationEvidenceTests(unittest.TestCase):
    def test_all_polls_accounted_for_and_null_not_observed_not_impossible(self):
        counts = INVENTORY["counts"]
        self.assertEqual(INVENTORY["station_count"], 40)
        self.assertEqual(counts["polls"], 40320)
        self.assertEqual(
            counts["polls"],
            counts["distinct_valid_station_bodies"]
            + counts["repeated_station_body"]
            + counts["transport_http_or_capture_failure"],
        )
        self.assertEqual(
            INVENTORY["amount_kinds"], {"positive": 421894, "zero": 759060}
        )
        self.assertEqual(amount_kind({"precipitation": None}), "null")
        self.assertEqual(amount_kind({}), "absent")

    def test_provider_totals_are_unweighted_sums_not_rates_multiplied_by_hours(self):
        page = FIXTURE["pages"][0]
        day = next(
            d for d in page["examples"] if d["forecast_date"] == "2026-11-21T00:00:00"
        )
        self.assertEqual(day["point_count"], 4)
        self.assertEqual(day["within_day_steps_hours"], {"6.0": 3})
        total = sum(Decimal(str(r["precipitation"])) for r in day["wet_rows"])
        self.assertEqual(total, Decimal("12.5"))
        self.assertEqual(Decimal(str(day["provider_total"])), total)
        self.assertEqual(total * 6, Decimal("75.0"))
        self.assertNotEqual(total * 6, Decimal(str(day["provider_total"])))

    def test_midnight_is_grouped_under_preceding_day_not_next_days_rain(self):
        day = FIXTURE["pages"][0]["examples"][0]
        midnight = day["wet_rows"][-1]
        self.assertEqual(midnight["forecastTime"], "2026-11-20T00:00:00")
        self.assertEqual(midnight["forecastDate"], "2026-11-19T00:00:00")
        self.assertEqual(midnight["precipitation"], 0.3)

    def test_daily_total_can_be_only_remaining_part_of_today(self):
        partial = INVENTORY["pages"][0]["days"][0]
        self.assertEqual(partial["point_count"], 1)
        self.assertTrue(partial["sum_matches"])
        self.assertEqual(partial["first_valid_time"], partial["last_valid_time"])

    def test_all_page_values_match_chart_without_cross_capture_join(self):
        for page in INVENTORY["pages"]:
            for index, day in enumerate(page["days"]):
                self.assertTrue(day["sum_matches"])
                # The final daily midnight point extends beyond the chart horizon.
                absent = int(index == len(page["days"]) - 1)
                self.assertEqual(day["chart_matches"], day["point_count"] - absent)
                self.assertEqual(day["chart_mismatches"], 0)
                self.assertEqual(day["chart_absent"], absent)

    def test_null_missing_invalid_not_zero_in_audit_sum(self):
        source = FIXTURE["archive"]["wet_ig_1h"]["point"]
        for row in (
            {"precipitation": None},
            {},
            {"precipitation": "0"},
            {"precipitation": -1},
            {"precipitation": True},
        ):
            hour = {"forecastTime": source["time"], **row}
            station = {
                "dailyForecasts": [
                    {
                        "forecastDate": "2026-11-02T00:00:00",
                        "hourlyForecasts": [hour],
                        "precipitation": 0,
                    }
                ]
            }
            days, _ = page_comparison(station, payload(source))
            self.assertIsNone(days[0]["unweighted_sum"])
            self.assertFalse(days[0]["sum_matches"])

    def test_provenance_and_ui_first_point_heuristic_are_preserved(self):
        self.assertIn("a=e[t-1]??e[t+1]", PROVIDER["ui"]["unit_formatter"])
        self.assertIn("Math.abs", PROVIDER["ui"]["unit_formatter"])
        for source in [
            *FIXTURE["archive"].values(),
            *FIXTURE["pages"],
            PROVIDER["ui"],
            PROVIDER["station_api"],
        ]:
            self.assertEqual(len(source["body_sha256"]), 64)
            self.assertTrue(source["url"].startswith("https://"))


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class ForecastPrecipitationTests(unittest.TestCase):
    def setUp(self):
        self.case = copy.deepcopy(FIXTURE["archive"]["wet_ig_1h"])

    def parse(self, first=None, second=None):
        return parse_forecast(
            payload(first or self.case["previous"], second or self.case["point"]), 1470
        ).points

    def test_captured_amount_keeps_number_and_explicit_preceding_hour(self):
        first, second = self.parse()
        self.assertIsNone(first.precipitation.value)
        self.assertEqual(first.precipitation.raw, 0.1)
        rain = second.precipitation
        self.assertEqual(rain.value, 0.2)
        self.assertEqual(rain.start, first.time)
        self.assertEqual(rain.end, second.time)
        self.assertEqual(rain.end - rain.start, timedelta(hours=1))
        self.assertEqual(rain.status, "value")

    def test_null_missing_and_invalid_values_still_keep_known_interval(self):
        for raw, status in (
            (None, "null"),
            ("0", "invalid"),
            (True, "invalid"),
            (-0.1, "out_of_range"),
            (float("nan"), "invalid"),
            (float("inf"), "invalid"),
            (10**400, "invalid"),
        ):
            row = {**self.case["point"], "precipitation": raw}
            first, second = self.parse(second=row)
            self.assertIsNone(second.precipitation.value)
            self.assertEqual(second.precipitation.status, status)
            self.assertEqual(second.precipitation.start, first.time)
            self.assertEqual(second.temperature.value, 9)
        row = self.case["point"]
        del row["precipitation"]
        self.assertEqual(self.parse(second=row)[1].precipitation.status, "missing")

    def test_zero_is_valid_and_does_not_override_rainy_condition(self):
        _, point = self.parse(second={**self.case["point"], "precipitation": 0})
        self.assertEqual(point.precipitation.value, 0)
        self.assertEqual(point.condition.value, "rainy")

    def test_missing_hour_does_not_expand_amount_window(self):
        _, point = self.parse(
            second={**self.case["point"], "time": "2026-11-02T02:00:00"}
        )
        self.assertIsNone(point.precipitation.value)
        self.assertIsNone(point.precipitation.start)
        self.assertEqual(point.precipitation.raw, 0.2)
        self.assertEqual(point.precipitation.status, "unverified_period")

    def test_model_transition_and_three_six_hour_points_remain_unadmitted(self):
        for name in ("wet_ecm-is_3h", "wet_ecm-is_6h"):
            case = FIXTURE["archive"][name]
            point = parse_forecast(
                payload(case["previous"], case["point"]), 1470
            ).points[-1]
            self.assertIsNone(point.precipitation.value)
            self.assertEqual(point.precipitation.raw, case["point"]["precipitation"])
            self.assertEqual(point.precipitation.status, "unverified_model_period")
        for first_model, last_model in (("unknown", "ig"), ("ig", "unknown")):
            _, point = self.parse(
                {**self.case["previous"], "model": first_model},
                {**self.case["point"], "model": last_model},
            )
            self.assertIsNone(point.precipitation.value)

    def test_midnight_amount_starts_on_previous_day(self):
        _, point = self.parse(
            {**self.case["previous"], "time": "2026-11-01T23:00:00"},
            {**self.case["point"], "time": "2026-11-02T00:00:00"},
        )
        self.assertEqual(point.precipitation.start.date().isoformat(), "2026-11-01")
        self.assertEqual(point.precipitation.end.date().isoformat(), "2026-11-02")

    def test_off_grid_hours_are_not_assumed_valid_accumulation_bounds(self):
        _, point = self.parse(
            {**self.case["previous"], "time": "2026-11-02T00:30:00"},
            {**self.case["point"], "time": "2026-11-02T01:30:00"},
        )
        self.assertIsNone(point.precipitation.value)

    def test_array_overlap_does_not_duplicate_rain_and_never_creates_daily_total(self):
        data = payload(self.case["previous"], self.case["point"])
        data["nextDays"] = copy.deepcopy(data["today"])
        batch = parse_forecast(data, 1470)
        self.assertEqual(len(batch.points), 2)
        self.assertEqual(batch.identical_duplicates, 2)
        self.assertEqual(batch.points[1].precipitation.value, 0.2)
        self.assertFalse(hasattr(batch, "daily_total"))
        self.assertFalse(hasattr(batch.points[1], "precipitation_probability"))

    def test_rain_only_revision_and_withdrawal_are_not_cached_as_unchanged(self):
        cache = ForecastCache(1470)
        data = synthetic()
        cache.update(data, request_id=0, now=START, monotonic=0)
        data["today"][1]["precipitation"] = 0.7
        cache.update(
            data, request_id=1, now=START + timedelta(seconds=60), monotonic=60
        )
        view = cache.view(START + timedelta(seconds=60), 60)
        self.assertEqual(view.points[1].precipitation.value, 0.7)
        self.assertEqual(view.content_changed_at, START + timedelta(seconds=60))
        data["today"][1]["precipitation"] = None
        cache.update(
            data, request_id=2, now=START + timedelta(seconds=120), monotonic=120
        )
        view = cache.view(START + timedelta(seconds=120), 120)
        self.assertIsNone(view.points[1].precipitation.value)
        self.assertEqual(view.points[1].precipitation.status, "null")
        self.assertEqual(view.content_changed_at, START + timedelta(seconds=120))

    def test_losing_and_restoring_predecessor_does_not_renew_content_age(self):
        cache = ForecastCache(1470)
        data = synthetic()
        cache.update(data, request_id=0, now=START, monotonic=0)
        trimmed = payload(*data["today"][1:])
        cache.update(
            trimmed, request_id=1, now=START + timedelta(seconds=3900), monotonic=3900
        )
        view = cache.view(START + timedelta(seconds=3900), 3900)
        self.assertIsNone(view.points[0].precipitation.value)
        self.assertEqual(view.content_changed_at, START)
        cache.update(
            data, request_id=2, now=START + timedelta(seconds=3960), monotonic=3960
        )
        view = cache.view(START + timedelta(seconds=3960), 3960)
        self.assertIsNotNone(view.points[0].precipitation.value)
        self.assertEqual(view.content_changed_at, START)
