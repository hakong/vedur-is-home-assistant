"""Daily summaries use only verified forecast points and intervals."""

import unittest
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

try:
    from custom_components.vedur_is.forecast import (
        daily_forecast_rows,
        forecast_rows,
        parse_forecast,
    )
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    PARSER_AVAILABLE = False
else:
    PARSER_AVAILABLE = True

try:
    from homeassistant.components.weather import WeatherEntityFeature
except ModuleNotFoundError:
    HA_AVAILABLE = False
else:
    from custom_components.vedur_is.location_entity import LocationForecast, PlaceWeather
    from custom_components.vedur_is.weather import FORECAST_FEATURES, StationForecast

    HA_AVAILABLE = True

START = datetime(2026, 12, 25, tzinfo=UTC)
NOW = START - timedelta(hours=1)


def row(hour, *, model="ig", temperature=None, icon="Cloudy", rain=0.25, wind=4):
    return {
        "time": (START + timedelta(hours=hour)).isoformat(),
        "model": model,
        "temperature": hour if temperature is None else temperature,
        "icon": icon,
        "precipitation": rain,
        "windSpeed": wind,
    }


def parse(rows):
    return parse_forecast({"today": rows, "nextDays": []}, 3471).points


def daily(rows, *, now=NOW, native=True):
    return daily_forecast_rows(parse(rows), now=now, native=native)


@unittest.skipUnless(PARSER_AVAILABLE, "Run in pinned HA container")
class DailyForecastTests(unittest.TestCase):
    def test_hourly_samples_and_next_midnight_precipitation(self):
        points = [row(hour) for hour in range(25)]
        result = daily(points)
        self.assertEqual(result, [{
            "datetime": START.isoformat(),
            "native_temperature": 23,
            "native_templow": 0,
            "condition": "cloudy",
            "native_wind_speed": 4,
            "native_precipitation": 6,
        }])
        # The next midnight's temperature belongs to the following day.
        self.assertEqual(daily(points, native=False)[0]["templow"], 0)
        self.assertEqual(daily(points, native=False)[0]["temperature"], 23)

    def test_three_and_six_hour_models_keep_days_but_not_unverified_rain(self):
        for step in (3, 6):
            with self.subTest(step=step):
                values = daily([row(h, model="ecm-is") for h in range(0, 25, step)])
                self.assertEqual(len(values), 1)
                self.assertEqual(values[0]["native_temperature"], 24 - step)
                self.assertNotIn("native_precipitation", values[0])

    def test_shifted_six_hour_samples_are_not_discarded(self):
        result = daily([row(h, model="ecm-is") for h in (3, 9, 15, 21)])
        self.assertEqual(result[0]["native_temperature"], 21)
        self.assertEqual(result[0]["native_templow"], 3)

    def test_mixed_models_use_time_weighted_condition_not_point_count(self):
        points = [row(h, icon="ClearSkyNight", wind=2) for h in range(6)]
        points += [row(h, model="ecm-is", icon="Snow", wind=8) for h in (6, 12, 18, 24)]
        result = daily(points)[0]
        self.assertEqual(result["condition"], "snowy")
        self.assertEqual(result["native_wind_speed"], 6.5)
        self.assertNotIn("native_precipitation", result)

    def test_clear_night_becomes_daily_sunny(self):
        result = daily([row(h, icon="ClearSkyNight", model="ecm-is") for h in (0, 6, 12, 18)])
        self.assertEqual(result[0]["condition"], "sunny")

    def test_partial_today_and_truncated_or_gappy_days_are_omitted(self):
        self.assertEqual(daily([row(h) for h in range(25)], now=START), [])
        self.assertEqual(daily([row(h) for h in range(13)]), [])
        self.assertEqual(daily([row(h) for h in (0, 1, 12, 18, 21)]), [])
        self.assertEqual(daily([row(h) for h in (6, 12, 18, 21)]), [])

    def test_future_days_remain_ordered_and_partial_last_day_is_omitted(self):
        result = daily([row(h, model="ecm-is") for h in range(0, 55, 6)])
        self.assertEqual([r["datetime"] for r in result], [
            START.isoformat(), (START + timedelta(days=1)).isoformat()
        ])

    def test_missing_temperature_does_not_invent_extremes(self):
        points = [row(h) for h in range(25)]
        points[12]["temperature"] = None
        result = daily(points)[0]
        self.assertNotIn("native_temperature", result)
        self.assertNotIn("native_templow", result)
        self.assertEqual(result["condition"], "cloudy")

    def test_unknown_rain_and_missing_final_interval_are_not_zero(self):
        points = [row(h, rain=0.0) for h in range(25)]
        self.assertEqual(daily(points)[0]["native_precipitation"], 0)
        points[10]["precipitation"] = None
        self.assertNotIn("native_precipitation", daily(points)[0])
        self.assertNotIn("native_precipitation", daily(points[:-1])[0])

    def test_midnight_rain_is_allocated_to_preceding_day(self):
        points = [row(h, rain=0.0) for h in range(49)]
        points[24]["precipitation"] = 5
        points[25]["precipitation"] = 2
        results = daily(points)
        self.assertEqual([r["native_precipitation"] for r in results], [5, 2])

    def test_dates_use_utc_even_if_ha_uses_another_timezone(self):
        now = NOW.astimezone(timezone(timedelta(hours=3)))
        self.assertEqual(daily([row(h) for h in range(25)], now=now)[0]["datetime"], START.isoformat())

    def test_hourly_output_unchanged_by_aggregation(self):
        points = parse([row(h, model="ecm-is") for h in (0, 3, 6, 12, 18, 24)])
        before = forecast_rows(points, native=True)
        daily_forecast_rows(points, now=NOW, native=True)
        self.assertEqual(forecast_rows(points, native=True), before)
        self.assertEqual(len(before), 6)


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class DailyWeatherEntityTests(unittest.IsolatedAsyncioTestCase):
    def setup_entity(self, cls=None, *, status="available", listed=True):
        cls = cls or StationForecast
        points = parse([row(h) for h in range(25)])
        coordinator = SimpleNamespace(
            view=SimpleNamespace(status=status, points=points),
            now=lambda: NOW,
        )
        entity = object.__new__(cls)
        if cls is StationForecast:
            entity.coordinator = coordinator
        else:
            entity.location = SimpleNamespace(
                coordinator=lambda _product: coordinator if listed else None,
                fixed=True,
                station_listed=lambda _product: listed,
            )
        return entity

    async def test_every_forecast_entity_implements_daily_and_hourly(self):
        for cls in (StationForecast, LocationForecast, PlaceWeather):
            with self.subTest(cls=cls):
                entity = self.setup_entity(cls)
                self.assertTrue(entity.supported_features & WeatherEntityFeature.FORECAST_DAILY)
                self.assertTrue(entity.supported_features & WeatherEntityFeature.FORECAST_HOURLY)
                self.assertEqual(len(await entity.async_forecast_daily()), 1)
                self.assertEqual(len(await entity.async_forecast_hourly()), 25)

    async def test_observation_only_station_is_not_advertised_as_forecast(self):
        entity = self.setup_entity(PlaceWeather, listed=False)
        self.assertEqual(entity.supported_features, WeatherEntityFeature(0))
        self.assertIsNone(await entity.async_forecast_daily())

    async def test_stale_weather_is_not_returned(self):
        for status in ("expired", "near_term_gap", "missing", "error"):
            entity = self.setup_entity(status=status)
            self.assertIsNone(await entity.async_forecast_daily())

    async def test_retained_cache_is_available_for_daily_summary(self):
        entity = self.setup_entity(status="retained")
        self.assertEqual(len(await entity.async_forecast_daily()), 1)

    async def test_daily_and_hourly_subscribers_get_updates(self):
        entity = self.setup_entity()
        self.assertEqual(entity.supported_features, FORECAST_FEATURES)
        entity._last_forecast = "snapshot"
        entity.async_update_listeners = AsyncMock()
        await entity._notify_changes()
        entity.async_update_listeners.assert_awaited_once_with(["hourly", "daily"])
