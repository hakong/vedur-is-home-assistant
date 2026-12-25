"""Regression cases for window coverage, icons, and precipitation intervals."""

import unittest
from datetime import UTC, datetime, timedelta

from tests.test_forecast import HA_AVAILABLE, payload

if HA_AVAILABLE:
    from custom_components.vedur_is.forecast import parse_forecast
    from custom_components.vedur_is.forecast_summary import summary_forecast_rows

START = datetime(2026, 12, 25, tzinfo=UTC)
NOW = START - timedelta(hours=1)


def row(hour, model="ig", **overrides):
    return {
        "time": (START + timedelta(hours=hour)).isoformat(),
        "model": model,
        "temperature": hour,
        "windSpeed": 4,
        "windDirection": 90,
        "icon": "Cloudy",
        "precipitation": 0.0,
        **overrides,
    }


def summary(rows, *, now=NOW, twice_daily=False):
    points = parse_forecast(payload(*rows), 1474).points
    return summary_forecast_rows(points, now=now, twice_daily=twice_daily)


@unittest.skipUnless(HA_AVAILABLE, "Run inside the pinned HA container")
class ForecastSummaryTests(unittest.TestCase):
    def test_cloudy_daytime_is_not_outvoted_by_clear_night(self):
        rows = [
            row(h, icon="Cloudy" if 8 <= h < 18 else "ClearSkyNight")
            for h in range(33)
        ]
        rows[17].update(windSpeed=13, windDirection=290)
        rows[18].update(windSpeed=10, windDirection=30)
        daily = summary(rows)[0]
        self.assertEqual(daily["condition"], "cloudy")
        self.assertEqual(daily["native_temperature"], 23)
        self.assertEqual(daily["native_templow"], 0)
        self.assertEqual(daily["native_wind_speed"], 13)
        self.assertEqual(daily["wind_bearing"], 290)
        day, night = summary(rows, twice_daily=True)
        self.assertEqual(day["datetime"], "2026-12-25T08:00:00+00:00")
        self.assertTrue(day["is_daytime"])
        self.assertEqual(day["condition"], "cloudy")
        self.assertEqual(day["native_templow"], 8)
        self.assertEqual(day["native_temperature"], 17)
        self.assertEqual(night["datetime"], "2026-12-25T18:00:00+00:00")
        self.assertFalse(night["is_daytime"])
        self.assertEqual(night["condition"], "clear-night")
        self.assertEqual(night["native_temperature"], 31)

    def test_sparse_condition_and_null_numeric_do_not_invent_values(self):
        rows = [row(h, icon="Rain" if h == 10 else None) for h in range(25)]
        rows[12].update(temperature=None, windSpeed=None)
        result = summary(rows)[0]
        self.assertNotIn("condition", result)
        self.assertNotIn("native_temperature", result)
        self.assertNotIn("native_templow", result)
        self.assertNotIn("native_wind_speed", result)
        self.assertEqual(result["native_precipitation"], 0)

    def test_missing_hourly_rows_are_not_coarse_points(self):
        self.assertEqual(summary([row(h) for h in range(0, 25, 2)]), [])
        self.assertEqual(summary([row(h) for h in range(24) if h != 6]), [])
        self.assertEqual(summary([row(h) for h in range(24)]), [])
        rows = [row(h) for h in range(25) if h != 6]
        self.assertEqual(summary(rows), [])
        self.assertEqual(len(summary(rows, twice_daily=True)), 1)

    def test_coarse_icon_weights_are_clipped_to_the_daytime_window(self):
        rows = [
            row(h, model="ecm-is", icon="Cloudy" if h == 12 else "PartlyCloudy")
            for h in (0, 3, 6, 9, 12, 18, 24, 30, 36)
        ]
        daily = summary(rows)[0]
        self.assertEqual(daily["condition"], "cloudy")
        self.assertEqual(daily["native_temperature"], 18)
        self.assertNotIn("native_precipitation", daily)
        day, night = summary(rows, twice_daily=True)
        self.assertEqual(day["native_templow"], 9)
        self.assertEqual(night["native_temperature"], 30)
        self.assertNotIn("native_precipitation", night)

    def test_precipitation_boundaries_are_end_inclusive_and_missing_is_unknown(self):
        rows = [row(h) for h in range(33)]
        for h, rain in ((8, 9), (18, 2), (24, 3), (32, 4)):
            rows[h]["precipitation"] = rain
        daily = summary(rows)[0]
        self.assertEqual(daily["native_precipitation"], 14)
        day, night = summary(rows, twice_daily=True)
        self.assertEqual(day["native_precipitation"], 2)
        self.assertEqual(night["native_precipitation"], 7)
        rows[24]["precipitation"] = None
        self.assertNotIn("native_precipitation", summary(rows)[0])
        self.assertNotIn("native_precipitation", summary(rows, twice_daily=True)[1])

    def test_active_period_is_not_reported_as_a_full_period(self):
        rows = [row(h) for h in range(33)]
        now = START + timedelta(hours=9)
        self.assertEqual(summary(rows, now=now), [])
        night, = summary(rows, now=now, twice_daily=True)
        self.assertFalse(night["is_daytime"])
