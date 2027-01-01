"""Forecast parser/cache contracts: captured rows and labelled synthetic faults."""

import copy
import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

try:
    from custom_components.vedur_is.forecast import (
        CHECK_SECONDS,
        CONDITIONS,
        MAX_ROWS,
        ForecastCache,
        InvalidForecast,
        parse_forecast,
        valid_time,
    )
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

EXAMPLES = json.loads(
    (Path(__file__).parent / "fixtures/forecast-evidence.json").read_text()
)["examples"]
START = datetime(2026, 11, 1, 23, tzinfo=UTC)


def payload(*rows):
    """Synthetic envelope around original or deliberately modified point rows."""
    return {"today": list(rows), "nextDays": []}


def captured(name):
    return copy.deepcopy(EXAMPLES[name]["rows"]["point"][0])


def synthetic(hours=8):
    base = captured("rain_icon_zero_amount")
    return payload(
        *[
            {**base, "time": (START + timedelta(hours=h)).isoformat()}
            for h in range(1, hours + 1)
        ]
    )


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class ForecastParserTests(unittest.TestCase):
    def test_captured_overlap_preserves_units_source_and_unknown_first_rain_period(
        self,
    ):
        batch = parse_forecast(EXAMPLES["overlap"]["rows"], 1474)
        self.assertEqual(batch.station_id, 1474)
        self.assertEqual(batch.source, "gottvedur_highchart")
        self.assertEqual(batch.identical_duplicates, 1)
        self.assertEqual(len(batch.points), 1)
        point = batch.points[0]
        self.assertEqual(point.time, START + timedelta(hours=1))
        self.assertEqual(point.temperature.value, 9)
        self.assertEqual(point.wind_speed.value, 6)
        self.assertEqual(point.wind_direction.value, 192)
        self.assertEqual(point.humidity.value, 98)
        self.assertEqual(point.condition.value, "rainy")
        self.assertEqual(point.condition.raw, "LightRain")
        self.assertIsNone(point.precipitation.value)
        self.assertEqual(point.precipitation.status, "no_previous_point")
        self.assertEqual(point.pressure.value, 1025)

    def test_captured_model_boundary_retains_spacing_and_null(self):
        rows = EXAMPLES["model_boundary"]["rows"]["nextDays"]
        first, second = parse_forecast(payload(*rows), 1474).points
        self.assertEqual((second.time - first.time).total_seconds(), 10800)
        self.assertEqual((first.model, second.model), ("ig", "ecm-is"))
        self.assertEqual(first.humidity.value, 88)
        self.assertEqual(second.humidity.status, "null")
        self.assertIsNone(second.humidity.value)
        self.assertEqual(second.temperature.value, 5)

    def test_captured_invalid_bearing_leaves_calm_and_temperature(self):
        point = parse_forecast(payload(captured("suspect_windDirection")), 6222).points[
            0
        ]
        self.assertEqual(point.wind_direction.raw, -99)
        self.assertEqual(point.wind_direction.status, "out_of_range")
        self.assertIsNone(point.wind_direction.value)
        self.assertEqual(point.wind_speed.value, 0)
        self.assertEqual(point.temperature.value, 8)

    def test_captured_explicit_night_and_same_model_revisions(self):
        point = parse_forecast(payload(captured("clear_night")), 1474).points[0]
        self.assertEqual(point.condition.value, "clear-night")
        old, new = [
            parse_forecast(payload(case["row"]), 1474).points[0]
            for case in EXAMPLES["same_model_revision"]
        ]
        self.assertEqual((old.time, old.model), (new.time, new.model))
        self.assertEqual(
            (old.condition.value, new.condition.value), ("rainy", "cloudy")
        )

    def test_all_reviewed_icons_exact_no_substrings_or_wind_inference(self):
        expected = {
            "sunny": ["ClearSky"],
            "clear-night": ["ClearSkyNight"],
            "partlycloudy": ["PartlyCloudy", "PartlyCloudyNight"],
            "cloudy": ["Cloudy", "CloudyNight", "Overcast"],
            "rainy": [
                "LightRain",
                "Rain",
                "RainShowers",
                "RainShowersNight",
                "LightRainShowers",
                "LightRainShowersNight",
                "LightDrizzle",
                "Drizzle",
                "FreezingRain",
            ],
            "snowy": [
                "LightSnow",
                "Snow",
                "SnowShowers",
                "SnowShowersNight",
                "BlowingSnow",
            ],
            "snowy-rainy": ["LightSleet", "Sleet", "SleetShowers", "SleetShowersNight"],
            "windy": ["Storm"],
            "exceptional": ["DustDevil", "DustStorm"],
            "fog": ["Fog", "FogDrizzle", "FogMist"],
            "hail": ["Hail", "HailNight"],
            "lightning": ["LightThunder", "Thunder"],
        }
        self.assertEqual(
            CONDITIONS,
            {
                code: condition
                for condition, codes in expected.items()
                for code in codes
            },
        )
        row = captured("rain_icon_zero_amount")
        for condition, codes in expected.items():
            for code in codes:
                point = parse_forecast(payload({**row, "icon": code}), 1474).points[0]
                self.assertEqual(point.condition.value, condition)
        for code in ("Stormy", "Clear sky", "clearsky", "HeavyRain", "Overcast "):
            point = parse_forecast(
                payload({**row, "icon": code, "windSpeed": 50}), 1474
            ).points[0]
            self.assertEqual(point.condition.status, "unmapped")
            self.assertEqual(point.condition.raw, code)
            self.assertIsNone(point.condition.value)

    def test_every_condition_has_a_sensor_state_label(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/vedur_is"
        for name in ("strings.json", "translations/en.json"):
            strings = json.loads((root / name).read_text())["entity"]["sensor"]
            for key in ("current_forecast_condition", "next_forecast_condition"):
                with self.subTest(file=name, sensor=key):
                    self.assertEqual(
                        set(strings[key]["state"]), set(CONDITIONS.values())
                    )

    def test_missing_null_invalid_zero_are_not_interchanged(self):
        row = captured("rain_icon_zero_amount")
        for raw, status in (
            (None, "null"),
            (True, "invalid"),
            ("0", "invalid"),
            (float("nan"), "invalid"),
            (float("inf"), "invalid"),
            (10**400, "invalid"),
            (0, "value"),
        ):
            point = parse_forecast(payload({**row, "temperature": raw}), 1474).points[0]
            self.assertEqual(point.temperature.status, status)
            self.assertEqual(point.temperature.value, 0 if status == "value" else None)
        del row["temperature"]
        self.assertEqual(
            parse_forecast(payload(row), 1474).points[0].temperature.status, "missing"
        )

    def test_quality_fields_are_independent_and_no_clamping(self):
        row = {
            **captured("rain_icon_zero_amount"),
            "humidity": 101,
            "temperature": -274,
            "windSpeed": -1,
            "windDirection": 360,
        }
        point = parse_forecast(payload(row), 1474).points[0]
        self.assertIsNone(point.temperature.value)
        self.assertEqual(point.humidity.raw, 101)
        self.assertIsNone(point.humidity.value)
        self.assertIsNone(point.wind_direction.value)
        self.assertEqual(point.dew_point.value, 8)
        self.assertEqual(point.condition.value, "rainy")

    def test_pressure_missing_or_invalid_does_not_change_other_fields(self):
        row = captured("rain_icon_zero_amount")
        for raw, status in (
            (None, "null"),
            (True, "invalid"),
            ("1025", "invalid"),
            (0, "out_of_range"),
            (-1, "out_of_range"),
        ):
            with self.subTest(raw=raw):
                point = parse_forecast(payload({**row, "pressure": raw}), 1474).points[
                    0
                ]
                self.assertEqual(point.pressure.status, status)
                self.assertIsNone(point.pressure.value)
                self.assertEqual(point.temperature.value, 9)
        del row["pressure"]
        self.assertEqual(
            parse_forecast(payload(row), 1474).points[0].pressure.status, "missing"
        )

    def test_bearing_requires_positive_same_point_wind(self):
        row = captured("rain_icon_zero_amount")
        for speed in (None, 0, -1, "2"):
            result = parse_forecast(payload({**row, "windSpeed": speed}), 1474).points[
                0
            ]
            self.assertIsNone(result.wind_direction.value)
        for bearing in (0, 360):
            result = parse_forecast(
                payload({**row, "windDirection": bearing}), 1474
            ).points[0]
            self.assertEqual(result.wind_direction.value, bearing)

    def test_conflicts_include_pressure_and_boolean_number_distinction(self):
        for key, value in (
            ("model", "other"),
            ("temperature", None),
            ("precipitation", True),
            ("pressure", 1000),
        ):
            data = copy.deepcopy(EXAMPLES["overlap"]["rows"])
            data["nextDays"][0][key] = value
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(InvalidForecast, "conflicting_time"),
            ):
                parse_forecast(data, 1474)

    def test_structure_errors_are_atomic_not_partial_success(self):
        row = captured("rain_icon_zero_amount")
        for data in (
            None,
            [],
            {"today": []},
            {"today": [], "nextDays": None},
            {"status": 500, **payload()},
            {"error": "oops", **payload()},
            payload(row, None),
            payload({**row, "model": ""}),
            payload(*synthetic()["today"][::-1]),
            payload(*([row] * (MAX_ROWS + 1))),
        ):
            with self.subTest(data=str(data)[:80]), self.assertRaises(InvalidForecast):
                parse_forecast(data, 1474)
        self.assertEqual(parse_forecast(payload(), 1474).points, ())
        self.assertEqual(
            parse_forecast(payload(row, row), 1474).identical_duplicates, 1
        )

    def test_strict_time_offsets_extreme_dates_and_station_identity(self):
        self.assertEqual(
            valid_time("2026-11-02T01:00:00+01:00"), START + timedelta(hours=1)
        )
        self.assertEqual(valid_time("2026-11-02T00:00:00").tzinfo, UTC)
        for raw in (
            None,
            "2026-11-02",
            "bad",
            "0001-01-01T00:00:00+14:00",
            "9999-12-31T23:59:59-14:00",
        ):
            with self.subTest(raw=raw), self.assertRaises(InvalidForecast):
                valid_time(raw)
        for station in (True, "1474", 0, -1):
            with self.assertRaises(InvalidForecast):
                parse_forecast(payload(), station)


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class ForecastCacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = ForecastCache(1474)
        self.data = synthetic()

    def update(self, data=None, seconds=0, sequence=0):
        self.cache.update(
            self.data if data is None else data,
            request_id=sequence,
            now=START + timedelta(seconds=seconds),
            monotonic=seconds,
        )

    def view(self, seconds=0):
        return self.cache.view(START + timedelta(seconds=seconds), seconds)

    def test_not_a_current_measurement_and_expiry_without_network(self):
        self.assertEqual(self.view().status, "waiting")
        self.update()
        view = self.view()
        self.assertEqual(view.status, "available")
        self.assertGreater(view.points[0].time, START)
        self.assertIsNone(view.model_issue_time)
        self.assertEqual(len(view.points), 8)
        self.assertEqual(self.view(CHECK_SECONDS).status, "expired")
        self.assertEqual(self.view(CHECK_SECONDS).points, ())
        self.assertIsNone(self.view(CHECK_SECONDS).condition_point)

    def test_condition_can_use_a_recent_past_point_without_adding_it_to_hourly(self):
        data = synthetic()
        data["today"][0]["icon"] = "ClearSkyNight"
        self.update(data, seconds=3900)
        before = self.view(5400)
        after = self.view(5401)
        self.assertEqual(before.condition_point.condition.value, "clear-night")
        self.assertEqual(after.condition_point.condition.value, "rainy")
        self.assertEqual(before.points, after.points)
        self.assertLess(before.condition_point.time, before.points[0].time)

    def test_condition_skips_unusable_icons_and_never_uses_a_distant_point(self):
        data = synthetic()
        data["today"][0]["icon"] = "UnknownProviderIcon"
        self.update(data)
        self.assertEqual(self.view().status, "available")
        self.assertIsNone(self.view().condition_point)
        self.update(data, seconds=3600, sequence=1)
        self.assertEqual(
            self.view(3600).condition_point.time, START + timedelta(hours=2)
        )

        self.update(payload(), seconds=3700, sequence=2)
        self.assertIsNone(self.view(3700).condition_point)

    def test_unchanged_success_stays_available_after_four_hours(self):
        self.update()
        elapsed = 4 * 3600
        self.update(seconds=elapsed, sequence=1)
        view = self.view(elapsed)
        self.assertEqual(view.status, "available")
        self.assertEqual(view.content_changed_at, START)
        self.assertEqual(view.last_success_at, START + timedelta(seconds=elapsed))
        self.assertEqual(self.view(elapsed + CHECK_SECONDS).status, "expired")

    def test_transport_and_body_failure_retain_only_until_original_deadline(self):
        self.update()
        self.cache.fail(
            "http_503", request_id=1, now=START + timedelta(seconds=900), monotonic=900
        )
        self.assertEqual(self.view(900).status, "retained")
        self.update({"status": 500}, seconds=1800, sequence=2)
        view = self.view(1800)
        self.assertEqual(view.status, "retained")
        self.assertEqual(view.last_success_at, START)
        self.assertEqual(self.view(CHECK_SECONDS).status, "expired")

    def test_conflict_does_not_partially_replace_usable_forecast(self):
        self.update()
        data = copy.deepcopy(self.data)
        data["nextDays"] = [{**data["today"][0], "temperature": 99}]
        self.update(data, seconds=900, sequence=1)
        view = self.view(900)
        self.assertEqual(view.status, "retained")
        self.assertEqual(view.last_result, "conflicting_time")
        self.assertEqual(view.points[0].temperature.value, 9)

    def test_captured_revision_updates_values_and_lease_without_run_claim(self):
        old, new = EXAMPLES["same_model_revision"]
        self.update(payload(old["row"]))
        self.update(payload(new["row"]), seconds=900, sequence=1)
        view = self.view(900)
        self.assertEqual(view.points[0].condition.value, "cloudy")
        self.assertEqual(view.content_changed_at, START + timedelta(seconds=900))
        self.assertIsNone(view.model_issue_time)

    def test_null_revision_withdraws_field_no_previous_value_filling(self):
        self.update()
        data = copy.deepcopy(self.data)
        data["today"][0]["humidity"] = None
        self.update(data, seconds=900, sequence=1)
        point = self.view(900).points[0]
        self.assertIsNone(point.humidity.value)
        self.assertEqual(point.temperature.value, 9)

    def test_empty_withdrawal_and_valid_recovery(self):
        self.update()
        self.update(payload(), seconds=900, sequence=1)
        self.assertEqual(self.view(900).status, "missing")
        self.update(seconds=1800, sequence=2)
        self.assertEqual(self.view(1800).status, "available")

    def test_pressure_only_hourly_revision_counts_as_changed_content(self):
        self.update()
        data = copy.deepcopy(self.data)
        data["today"][1]["pressure"] += 1
        self.update(data, seconds=900, sequence=1)
        self.assertEqual(
            self.view(900).content_changed_at, START + timedelta(seconds=900)
        )

    def test_future_horizon_extension_allows_recovery(self):
        self.update()
        self.assertEqual(self.view(CHECK_SECONDS).status, "expired")
        self.update(synthetic(hours=9), seconds=CHECK_SECONDS + 1, sequence=1)
        self.assertEqual(self.view(CHECK_SECONDS + 1).status, "available")

    def test_later_nonhourly_revisions_do_not_change_hourly_spacing(self):
        data = synthetic()
        data["nextDays"] = [
            {
                **data["today"][-1],
                "model": "ecm-is",
                "time": (START + timedelta(hours=11)).isoformat(),
            }
        ]
        self.update(data)
        for step in range(1, 17):
            data["nextDays"][0]["temperature"] += 1
            self.update(data, seconds=step * 900, sequence=step)
        view = self.view(4 * 3600)
        self.assertEqual(view.status, "available")
        self.assertEqual(view.points[-1].model, "ecm-is")
        self.assertEqual(view.points[-1].time, START + timedelta(hours=11))

    def test_elapsed_points_do_not_change_response_diagnostic(self):
        data = synthetic(hours=2)
        data["nextDays"] = [
            {
                **data["today"][-1],
                "model": "ecm-is",
                "time": (START + timedelta(hours=5)).isoformat(),
            }
        ]
        self.update(data)
        self.update(data, seconds=4 * 3600, sequence=1)
        view = self.view(4 * 3600)
        self.assertEqual(view.points[0].time, START + timedelta(hours=5))
        self.assertEqual(view.content_changed_at, START)

    def test_gap_does_not_hide_later_points_or_create_rain_amount(self):
        data = synthetic()
        del data["today"][2:4]
        self.update(data)
        view = self.view()
        self.assertEqual(len(view.points), 6)
        self.assertEqual(view.points[2].time, START + timedelta(hours=5))
        self.assertIsNone(view.points[2].precipitation.value)
        self.assertEqual(view.points[2].precipitation.status, "unverified_period")
        self.assertEqual(self.view(7201).status, "expired")

    def test_far_future_or_only_past_is_not_current_forecast(self):
        for hours in (-24, 24, 100000):
            self.cache = ForecastCache(1474)
            row = {
                **self.data["today"][0],
                "time": (START + timedelta(hours=hours)).isoformat(),
            }
            self.update(payload(row))
            self.assertEqual(self.view().status, "near_term_gap")
            self.assertEqual(self.view().points, ())

    def test_late_request_cannot_replace_newer_success_or_empty(self):
        self.update(sequence=2)
        self.update(payload(), seconds=60, sequence=1)
        self.assertEqual(self.view(60).status, "available")
        self.update(payload(), seconds=120, sequence=3)
        self.update(seconds=180, sequence=2)
        self.assertEqual(self.view(180).status, "missing")
        self.cache.fail(
            "timeout", request_id=0, now=START + timedelta(seconds=240), monotonic=240
        )
        self.assertEqual(self.view(240).last_result, "empty")

    def test_clock_rollback_requires_a_fresh_response_to_restore_elapsed_points(self):
        self.update()
        self.update(seconds=3000, sequence=1)
        view = self.cache.view(START - timedelta(hours=1), 3900)
        self.assertEqual(view.status, "near_term_gap")
        self.assertFalse(view.points)
        self.assertIsNone(view.condition_point)
        elapsed = 4 * 3600
        view = self.cache.view(START - timedelta(hours=1), elapsed)
        self.assertEqual(view.status, "expired")
        self.cache.update(self.data, request_id=2, now=START, monotonic=elapsed + 1)
        view = self.cache.view(START, elapsed + 1)
        self.assertEqual(view.points[0].time, START + timedelta(hours=1))
        self.assertEqual(view.condition_point, view.points[0])

    def test_forward_wall_jump_latches_expiry_and_does_not_restore_old_points(self):
        self.update()
        self.assertEqual(
            self.cache.view(START + timedelta(hours=4), 1).status, "expired"
        )
        self.assertEqual(self.cache.view(START, 2).status, "expired")
        self.update({"status": 503}, seconds=3, sequence=1)
        self.assertEqual(self.view(3).status, "expired")
        self.update(seconds=4, sequence=2)
        view = self.view(4)
        self.assertEqual(view.status, "available")
        self.assertEqual(view.condition_point.time, START + timedelta(hours=1))
        self.assertEqual(view.points[0], view.condition_point)

    def test_new_station_cache_cannot_inherit_other_station_values(self):
        self.update()
        other = ForecastCache(31475)
        self.assertEqual(other.view(START, 0).status, "waiting")
        self.assertEqual(other.view(START, 0).points, ())

    def test_restart_starts_empty_not_restored_as_fresh(self):
        self.update()
        self.cache = ForecastCache(1474)
        self.assertEqual(self.view().status, "waiting")

    def test_successful_check_recovers_without_new_forecast_content(self):
        self.update()
        self.assertEqual(self.view(CHECK_SECONDS).expiry_reason, "check_overdue")
        self.update(seconds=CHECK_SECONDS, sequence=1)
        view = self.view(CHECK_SECONDS)
        self.assertEqual(view.status, "available")
        self.assertEqual(view.content_changed_at, START)

    def test_three_hour_model_cadence_does_not_require_hourly_content_changes(self):
        self.update()
        for quarter in range(1, 14):
            seconds = quarter * 900
            self.update(seconds=seconds, sequence=quarter)
            self.assertEqual(self.view(seconds).status, "available")
        self.assertEqual(self.view(seconds).content_changed_at, START)

    def test_partial_response_withdraws_points(self):
        self.update()
        self.update(payload(*self.data["today"][:2]), seconds=900, sequence=1)
        self.assertEqual(len(self.view(900).points), 2)
        self.assertEqual(
            self.view(900).content_changed_at, START + timedelta(seconds=900)
        )

    def test_empty_check_expires_too_and_can_be_confirmed_again(self):
        self.update(payload())
        self.assertEqual(self.view().status, "missing")
        self.cache.fail(
            "timeout", request_id=1, now=START + timedelta(seconds=900), monotonic=900
        )
        view = self.view(CHECK_SECONDS)
        self.assertEqual(view.status, "expired")
        self.assertEqual(view.expiry_reason, "check_overdue")
        self.update(payload(), seconds=CHECK_SECONDS + 1, sequence=2)
        self.assertEqual(self.view(CHECK_SECONDS + 1).status, "missing")

    def test_mutating_callers_payload_does_not_change_cached_values(self):
        self.update()
        self.data["today"][0]["temperature"] = 99
        self.data["today"].clear()
        self.assertEqual(self.view().points[0].temperature.value, 9)
        self.assertEqual(len(self.view().points), 8)
