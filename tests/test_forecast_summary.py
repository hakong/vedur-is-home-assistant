"""Provider station days and timestamped snapshots, without inferred values."""

import copy
import json
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests.test_forecast import HA_AVAILABLE

if HA_AVAILABLE:
    from custom_components.vedur_is.forecast import InvalidForecast
    from custom_components.vedur_is.forecast_summary import parse_station_forecast

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures/station-outlook.json").read_text()
)
NOW = datetime.fromisoformat(CAPTURE["received_utc"])


@unittest.skipUnless(HA_AVAILABLE, "Run inside the pinned HA container")
class ForecastSummaryTests(unittest.TestCase):
    def setUp(self):
        self.payload = copy.deepcopy(CAPTURE["station"])
        self.first, self.last = self.payload["dailyForecasts"]
        self.points = self.last["hourlyForecasts"]

    def rows(self, twice=False, now=NOW):
        outlook = parse_station_forecast(self.payload, 1474)
        return outlook.rows(now, twice_daily=twice)

    def test_station_day_includes_next_midnight_and_noon_wind(self):
        partial, complete = self.rows()
        self.assertEqual(partial["native_temperature"], 7)
        self.assertNotIn("condition", partial)
        self.assertNotIn("native_wind_speed", partial)
        self.assertNotIn("native_precipitation", partial)
        self.assertEqual(
            complete,
            {
                "datetime": "2026-11-30T00:00:00+00:00",
                "condition": "snowy",
                "native_temperature": 2,
                "native_templow": -6,
                "native_precipitation": 5.5,
                "native_wind_speed": 3,
                "wind_bearing": 99,
            },
        )

    def test_daily_fields_are_not_recomputed_from_the_points(self):
        self.last.update(
            highestTemperature=5, lowestTemperature=-7, windSpeed=4,
            precipitation=0, windDirection=160,
        )
        self.last["iconsByTime"]["12"] = "ClearSkyNight"
        day = self.rows()[-1]
        self.assertEqual(day["condition"], "clear-night")
        self.assertEqual(day["native_temperature"], 5)
        self.assertEqual(day["native_templow"], -7)
        self.assertEqual(day["native_wind_speed"], 4)
        self.assertEqual(day["wind_bearing"], 160)
        self.assertEqual(day["native_precipitation"], 0)

    def test_midnight_is_not_relabelled_as_the_previous_evening(self):
        first, noon, midnight = self.rows(True)
        self.assertEqual(first["datetime"], "2026-11-24T00:00:00+00:00")
        self.assertEqual(first["humidity"], 86)
        self.assertEqual(noon["datetime"], "2026-11-30T12:00:00+00:00")
        self.assertTrue(noon["is_daytime"])
        self.assertEqual(noon["native_temperature"], -2)
        self.assertEqual(noon["condition"], "snowy")
        self.assertEqual(midnight["datetime"], "2026-12-01T00:00:00+00:00")
        self.assertFalse(midnight["is_daytime"])
        self.assertEqual(midnight["condition"], "rainy")
        self.assertEqual(midnight["native_wind_speed"], 9)
        for point in (first, noon, midnight):
            self.assertNotIn("native_templow", point)
            self.assertNotIn("native_precipitation", point)
        after_noon = datetime.fromisoformat(noon["datetime"]) + timedelta(seconds=1)
        self.assertEqual(self.rows(True, after_noon), [midnight])
        self.assertEqual(len(self.rows(now=after_noon)), 1)

    def test_unknowns_and_invalid_fields_are_not_filled(self):
        self.last.update(precipitation=None, windSpeed=0, windDirection=99)
        self.last["iconsByTime"]["12"] = "NeverSeen"
        self.points[1].update(humidity=105, windDirection=-99, icon=None)
        for row in (self.rows()[-1], self.rows(True)[1]):
            for key in (
                "native_precipitation", "wind_bearing", "humidity", "condition"
            ):
                self.assertNotIn(key, row)
        self.assertEqual(self.rows()[-1]["native_wind_speed"], 0)
        self.points[1]["temperature"] = None
        self.assertFalse(any(row["is_daytime"] for row in self.rows(True)))

    def test_gaps_and_null_rain_do_not_pass_as_full_days(self):
        self.points[1]["precipitation"] = None
        self.assertNotIn("native_precipitation", self.rows()[-1])
        start = datetime.fromisoformat(self.last["forecastDate"])
        self.last["hourlyForecasts"] = [
            {"forecastTime": (start + timedelta(hours=h)).isoformat(),
             "precipitation": 1}
            for h in (3, 6, 9, 15, 18, 21, 24)
        ]
        self.assertNotIn("native_precipitation", self.rows()[-1])

    def test_wrong_station_errors_and_ambiguous_times_rejected(self):
        for update in (
            {"stationId": 1},
            {"status": 500},
            {"dailyForecasts": None},
            {"dailyForecasts": [self.first, self.first]},
        ):
            with self.assertRaises(InvalidForecast):
                parse_station_forecast({**self.payload, **update}, 1474)
        for bad in (self.points[0]["forecastTime"], self.first["forecastDate"], "bad"):
            self.points[1]["forecastTime"] = bad
            with self.assertRaises(InvalidForecast):
                self.rows()
