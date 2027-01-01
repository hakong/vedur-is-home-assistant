"""Provider daily summaries and their independent cache."""

import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

try:
    from custom_components.vedur_is.daily_forecast import (
        DailyForecastCache,
        daily_forecast_rows,
        parse_daily_forecast,
    )
    from custom_components.vedur_is.forecast import InvalidForecast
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
    from custom_components.vedur_is.weather import StationForecast

    HA_AVAILABLE = True

START = datetime(2026, 12, 25, tzinfo=UTC)
NOW = START - timedelta(hours=1)
SID = 1474


def provider_day(start=START, step=6, amount=1):
    """Synthetic station endpoint row, based on the archived field contract."""
    return {
        "forecastDate": start.isoformat(),
        "highestTemperature": 9,
        "lowestTemperature": -4,
        "windSpeed": 7,
        "windDirection": 266,
        "iconsByTime": {"00": "ClearSkyNight", "12": "Cloudy", "18": "Snow"},
        "precipitation": amount * (24 // step),
        "hourlyForecasts": [
            {
                "forecastDate": start.isoformat(),
                "forecastTime": (start + timedelta(hours=h)).isoformat(),
                "temperature": 2,
                "windSpeed": 1,
                "icon": "ClearSkyNight",
                "precipitation": amount,
            }
            for h in range(step, 25, step)
        ],
    }


def payload(*days, station_id=SID):
    return {"stationId": station_id, "dailyForecasts": list(days)}


def daily(*days, native=True):
    return daily_forecast_rows(
        parse_daily_forecast(payload(*days), SID).points, native=native
    )


@unittest.skipUnless(PARSER_AVAILABLE, "Run in pinned HA container")
class DailyForecastTests(unittest.TestCase):
    def test_native_values_not_hourly_aggregate(self):
        self.assertEqual(daily(provider_day()), [{
            "datetime": START.isoformat(),
            "native_temperature": 9,
            "native_templow": -4,
            "condition": "cloudy",
            "native_wind_speed": 7,
            "wind_bearing": 266,
            "native_precipitation": 4,
        }])
        self.assertEqual(daily(provider_day(), native=False)[0]["templow"], -4)

    def test_noon_missing_unknown_or_clear_night_never_fabricates_sunny(self):
        for icon in (None, "unknown", "ClearSkyNight", {}):
            with self.subTest(icon=icon):
                day = provider_day()
                day["iconsByTime"]["12"] = icon
                result = daily(day)[0]
                self.assertEqual(
                    result.get("condition"),
                    "clear-night" if icon == "ClearSkyNight" else None,
                )

    def test_complete_1_3_6_hour_days_keep_provider_total_including_zero(self):
        for step in (1, 3, 6):
            for amount in (0, 0.25):
                with self.subTest(step=step, amount=amount):
                    day = provider_day(step=step, amount=amount)
                    self.assertEqual(
                        daily(day)[0]["native_precipitation"], day["precipitation"]
                    )

    def test_incomplete_missing_final_midnight_missing_amount_or_bad_total(self):
        for change in (
            lambda d: d["hourlyForecasts"].pop(0),
            lambda d: d["hourlyForecasts"].pop(),
            lambda d: d["hourlyForecasts"].pop(2),
            lambda d: d["hourlyForecasts"][1].update(precipitation=None),
            lambda d: d.update(precipitation=123),
            lambda d: d["hourlyForecasts"][0].update(forecastDate="wrong"),
            lambda d: d["hourlyForecasts"].insert(1, d["hourlyForecasts"][0]),
            lambda d: d.update(hourlyForecasts=[]),
        ):
            day = provider_day(step=3)
            change(day)
            self.assertNotIn("native_precipitation", daily(day)[0])
            self.assertEqual(daily(day)[0]["native_temperature"], 9)

    def test_lone_wider_step_to_midnight_does_not_prove_coverage(self):
        for step, missing in ((1, 2), (3, 1)):
            with self.subTest(step=step):
                day = provider_day(step=step, amount=0)
                del day["hourlyForecasts"][-missing - 1:-1]
                row = daily(day)[0]
                self.assertNotIn("native_precipitation", row)
                self.assertEqual(row["native_temperature"], 9)

    def test_repeated_wider_intervals_can_complete_a_day(self):
        day = provider_day(step=1, amount=0)
        day["hourlyForecasts"][18:] = provider_day(step=3, amount=0)["hourlyForecasts"][-2:]
        self.assertEqual(daily(day)[0]["native_precipitation"], 0)

    def test_archived_partial_day_does_not_report_zero(self):
        fixture = json.loads(
            Path(__file__).with_name("fixtures").joinpath(
                "forecast-page-evidence.json"
            ).read_text()
        )
        day = {**fixture["sample_day"], "hourlyForecasts": [fixture["sample_hour"]]}
        rows = daily(day)
        self.assertEqual(rows[0]["native_temperature"], -5)
        self.assertNotIn("native_precipitation", rows[0])

    def test_archived_complete_coarse_day_uses_provider_total(self):
        fixture = json.loads(
            Path(__file__).with_name("fixtures").joinpath(
                "forecast-precipitation-evidence.json"
            ).read_text()
        )
        example = next(
            day for day in fixture["pages"][0]["examples"]
            if day["forecast_date"] == "2026-11-21T00:00:00"
        )
        day = {
            "forecastDate": example["forecast_date"],
            "precipitation": example["provider_total"],
            "hourlyForecasts": example["wet_rows"],
        }
        self.assertEqual(daily(day)[0]["native_precipitation"], 12.5)

    def test_archived_noon_and_midnight_are_instants_not_half_day_summaries(self):
        capture = json.loads(
            Path(__file__).with_name("fixtures").joinpath("station-outlook.json").read_text()
        )
        batch = parse_daily_forecast(capture["station"], SID)
        first, noon, midnight = daily_forecast_rows(batch.snapshots, native=True)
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
        for row in (first, noon, midnight):
            self.assertNotIn("native_templow", row)
            self.assertNotIn("native_precipitation", row)
        self.assertEqual(batch.points[-1].precipitation, 5.5)

    def test_missing_snapshot_fields_are_not_derived(self):
        day = provider_day()
        day["hourlyForecasts"][1].update(
            humidity=105, windSpeed=0, windDirection=270, icon=None, precipitation=None
        )
        day["hourlyForecasts"][-1]["temperature"] = None
        batch = parse_daily_forecast(payload(day), SID)
        self.assertEqual(daily_forecast_rows(batch.snapshots, native=True), [{
            "datetime": (START + timedelta(hours=12)).isoformat(),
            "is_daytime": True,
            "native_wind_speed": 0,
            "native_temperature": 2,
        }])
        self.assertIsNone(batch.points[0].precipitation)
        day["hourlyForecasts"][0].update(forecastTime=day["hourlyForecasts"][1]["forecastTime"])
        self.assertFalse(parse_daily_forecast(payload(day), SID).snapshots)

    def test_snapshot_expires_after_noon_without_dropping_the_day(self):
        cache = DailyForecastCache(SID)
        noon = START + timedelta(hours=12)
        cache.update(payload(provider_day()), request_id=0, now=noon, monotonic=0)
        before = cache.view(noon, 0)
        after = cache.view(noon + timedelta(seconds=1), 1)
        self.assertEqual(len(before.snapshots), 2)
        self.assertEqual(after.snapshots, before.snapshots[1:])
        self.assertEqual(after.points, before.points)
        self.assertFalse(cache.view(noon + timedelta(hours=1), 3600).snapshots)

    def test_clock_correction_restores_day_and_snapshots_only_after_refresh(self):
        cache = DailyForecastCache(SID)
        data = payload(provider_day())
        cache.update(data, request_id=0, now=START, monotonic=0)
        original = cache.view(START, 0)
        cache.view(START + timedelta(days=1), 1)
        self.assertEqual(cache.view(START, 2).status, "expired")
        cache.update(data, request_id=1, now=START, monotonic=3)
        refreshed = cache.view(START, 3)
        self.assertEqual(refreshed.points, original.points)
        self.assertEqual(refreshed.snapshots, original.snapshots)

    def test_missing_or_reversed_temperature_and_calm_wind(self):
        day = provider_day()
        day.update(highestTemperature=-20, windSpeed=0)
        result = daily(day)[0]
        self.assertNotIn("native_temperature", result)
        self.assertNotIn("native_templow", result)
        self.assertEqual(result["native_wind_speed"], 0)
        self.assertNotIn("wind_bearing", result)

    def test_invalid_identity_days_and_order_are_atomic(self):
        day = provider_day()
        for bad in (
            payload(day, station_id=1),
            {"stationId": str(SID), "dailyForecasts": [day]},
            payload(day, day),
            payload(provider_day(START + timedelta(days=1)), day),
            payload({**day, "forecastDate": "2026-12-25T12:00:00"}),
            {"stationId": SID, "dailyForecasts": {}},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(InvalidForecast):
                    parse_daily_forecast(bad, SID)

    def test_cache_retains_then_expires_without_refresh_and_culls_past_day(self):
        cache = DailyForecastCache(SID)
        cache.update(payload(provider_day(), provider_day(START + timedelta(days=1))),
                     request_id=0, now=START, monotonic=0)
        self.assertEqual(cache.view(START, 0).status, "available")
        self.assertEqual(len(cache.view(START, 0).points), 2)
        cache.fail("http_503", request_id=1, now=START, monotonic=1)
        self.assertEqual(cache.view(START, 1).status, "retained")
        self.assertEqual(cache.view(START + timedelta(hours=1), 3601).status, "expired")
        tomorrow = START + timedelta(days=1)
        cache.update(payload(provider_day(), provider_day(tomorrow)),
                     request_id=2, now=tomorrow, monotonic=86400)
        self.assertEqual([p.time for p in cache.view(tomorrow, 86400).points], [tomorrow])

    def test_invalid_response_retains_only_already_verified_station(self):
        cache = DailyForecastCache(SID)
        cache.update(payload(provider_day()), request_id=0, now=NOW, monotonic=0)
        cache.update(payload(provider_day(), station_id=2), request_id=1,
                     now=NOW, monotonic=1)
        self.assertEqual(cache.view(NOW, 1).status, "retained")
        self.assertEqual(cache.view(NOW, 1).points[0].temperature, 9)


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class DailyWeatherEntityTests(unittest.IsolatedAsyncioTestCase):
    def setup_entity(self, cls=None, *, enabled=False, listed=True,
                     status="available", selected=SID, daily_station=SID):
        cls = cls or StationForecast
        entity = object.__new__(cls)
        entity.entry = SimpleNamespace(options={"daily_forecast": enabled})
        entity._init_daily()
        coordinator = SimpleNamespace(station_id=selected)
        if cls is StationForecast:
            entity.coordinator = coordinator
        else:
            entity.location = SimpleNamespace(
                coordinator=lambda _product: coordinator if listed else None,
                fixed=True,
                station_listed=lambda _product: listed,
            )
        batch = parse_daily_forecast(payload(provider_day()), SID)
        entity._daily_lease = SimpleNamespace(coordinator=SimpleNamespace(
            station_id=daily_station,
            view=SimpleNamespace(status=status, points=batch.points, snapshots=batch.snapshots),
        ))
        return entity

    async def test_all_forecast_entities_opt_in_and_only_when_matching_station(self):
        for cls in (StationForecast, LocationForecast, PlaceWeather):
            with self.subTest(cls=cls):
                entity = self.setup_entity(cls)
                self.assertEqual(entity.supported_features, WeatherEntityFeature.FORECAST_HOURLY)
                self.assertIsNone(await entity.async_forecast_daily())
                self.assertIsNone(await entity.async_forecast_twice_daily())
                entity.entry.options["daily_forecast"] = True
                self.assertTrue(entity.supported_features & WeatherEntityFeature.FORECAST_DAILY)
                self.assertTrue(entity.supported_features & WeatherEntityFeature.FORECAST_TWICE_DAILY)
                self.assertEqual(len(await entity.async_forecast_twice_daily()), 2)
                self.assertEqual(len(await entity.async_forecast_daily()), 1)
                entity._daily_lease.coordinator.station_id = 2
                self.assertIsNone(await entity.async_forecast_daily())
                self.assertIsNone(await entity.async_forecast_twice_daily())

    async def test_observation_only_station_does_not_advertise_forecasts(self):
        entity = self.setup_entity(PlaceWeather, listed=False, enabled=True)
        self.assertEqual(entity.supported_features, WeatherEntityFeature(0))
        self.assertIsNone(await entity.async_forecast_daily())

    async def test_daily_failure_is_independent(self):
        for status in ("expired", "missing", "error"):
            entity = self.setup_entity(enabled=True, status=status)
            self.assertIsNone(await entity.async_forecast_daily())
        entity = self.setup_entity(enabled=True, status="retained")
        self.assertEqual(len(await entity.async_forecast_daily()), 1)

    async def test_independent_listener_notifications(self):
        entity = self.setup_entity(enabled=True)
        entity._last_forecast = "hourly"
        entity._last_daily = "daily"
        entity.async_update_listeners = AsyncMock()
        await entity._notify_changes()
        entity.async_update_listeners.assert_awaited_once_with(["hourly"])
        entity.async_update_listeners.reset_mock()
        await entity._notify_daily_changes()
        entity.async_update_listeners.assert_awaited_once_with(["daily", "twice_daily"])

    async def test_moving_location_does_not_publish_inflight_old_station(self):
        entity = self.setup_entity(enabled=True)
        old = SimpleNamespace(
            coordinator=SimpleNamespace(station_id=SID, subscribe=Mock()),
            release=AsyncMock(),
        )
        new = SimpleNamespace(
            coordinator=SimpleNamespace(station_id=2, subscribe=Mock(return_value=Mock())),
            release=AsyncMock(),
        )
        entity._daily_lease = None
        entity._daily_target = SID
        entity._daily_changed = Mock()
        entity.hass = None

        async def acquire(_product, station):
            if station == SID:
                entity.coordinator.station_id = 2
                entity._daily_target = 2
                return old
            return new

        pool = SimpleNamespace(acquire=AsyncMock(side_effect=acquire))
        with patch("custom_components.vedur_is.station_runtime", return_value=pool):
            await entity._follow_daily_station()
        old.release.assert_awaited_once()
        old.coordinator.subscribe.assert_not_called()
        new.coordinator.subscribe.assert_called_once()
        entity._daily_changed.assert_called_once()
        self.assertIs(entity._daily_lease, new)
        await entity._stop_daily()
        new.release.assert_awaited_once()
