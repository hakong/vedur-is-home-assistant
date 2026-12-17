"""Captured wet, dry and incomplete hours through the parser and a real HA entry."""

import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tests.test_temperature_runtime import HA_AVAILABLE, ROOT

if HA_AVAILABLE:
    from aiohttp import ClientSession, web
    from homeassistant import bootstrap, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import InvalidData
    from homeassistant.helpers import entity_registry as er

    from custom_components.vedur_is.rain import (
        RAIN_SOURCE,
        completed_hour,
        parse_precipitation,
    )
    from custom_components.vedur_is.rain_coordinator import RainCoordinator
    from custom_components.vedur_is.temperature import InvalidResponse

CAPTURE = json.loads((ROOT / "tests/fixtures/official-hourly-rain.json").read_text())


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


WET = CAPTURE["wet"]
WET_END = stamp(WET["time"])


def hour(offset=0, **fields):
    """Create synthetic transitions around the captured wet hour."""
    row = {**WET, "time": (WET_END + timedelta(hours=offset)).isoformat(), **fields}
    return [row]


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class RainParserTests(unittest.TestCase):
    def test_captured_wet_dry_and_partial_hours(self):
        for case, result, expected in (
            ("wet", "value", 0.3),
            ("midnight", "value", 0.5),
            ("reykjavik", "value", 0),
            ("lonakvisl", "value", 0),
            ("airport", "null", None),
            ("provisional", "missing_field", None),
        ):
            with self.subTest(case=case):
                row = CAPTURE[case]
                end = stamp(row["time"])
                reading = parse_precipitation([row], row["station"], end)
                self.assertEqual(reading.time, end)
                self.assertEqual((reading.result, reading.value), (result, expected))

    def test_requires_six_measurements_for_wet_or_dry_total(self):
        for count in (None, 0, 1, 5, 7, "6", 6.0, True):
            for amount in (0, 0.3):
                with self.subTest(count=count, amount=amount):
                    reading = parse_precipitation(
                        hour(count_measurements=count, r=amount), 1474, WET_END
                    )
                    self.assertIsNone(reading.value)

    def test_null_missing_and_empty_are_not_dry(self):
        rows = hour(r=None)
        self.assertEqual(parse_precipitation(rows, 1474, WET_END).result, "null")
        del rows[0]["r"]
        self.assertEqual(
            parse_precipitation(rows, 1474, WET_END).result, "missing_field"
        )
        self.assertEqual(parse_precipitation([], 1474, WET_END).result, "omitted")

    def test_exact_hour_not_previous_or_next(self):
        other_hours = hour(-1, r=0) + hour(1, r=10)
        self.assertEqual(
            parse_precipitation(other_hours, 1474, WET_END).result, "omitted"
        )
        reading = parse_precipitation(other_hours + hour(), 1474, WET_END)
        self.assertEqual(reading.value, WET["r"])

    def test_invalid_rows_rejected(self):
        for field, value, reason in (
            ("station", 31475, "wrong_station"),
            ("station", None, "wrong_station"),
            ("r", -1, "invalid_precipitation"),
            ("r", "0.2", "invalid_precipitation"),
            ("r", True, "invalid_precipitation"),
            ("r", float("nan"), "invalid_precipitation"),
            ("r", float("inf"), "invalid_precipitation"),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(InvalidResponse, reason):
                    parse_precipitation(hour(**{field: value}), 1474, WET_END)
        with self.assertRaisesRegex(InvalidResponse, "duplicate_hour"):
            parse_precipitation(hour() + hour(r=0.5), 1474, WET_END)
        with self.assertRaisesRegex(InvalidResponse, "invalid_hour_end"):
            parse_precipitation([], 1474, WET_END + timedelta(minutes=10))

    def test_choose_closed_hour_across_utc_midnight(self):
        midnight = stamp("2026-11-26T00:00:00")
        before = midnight + timedelta(minutes=19, seconds=59)
        ready = midnight + timedelta(minutes=20)
        self.assertEqual(
            completed_hour(before.timestamp()), midnight - timedelta(hours=1)
        )
        self.assertEqual(completed_hour(ready.timestamp()), midnight)


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class RainRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        Path(self.temp.name, "custom_components").symlink_to(
            ROOT / "custom_components", target_is_directory=True
        )
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.wall = WET_END.timestamp() + 20 * 60
        self.mono = 1000
        self.status = 200
        self.headers = {}
        self.requests = []
        self.body = [WET]
        app = web.Application()
        app.router.add_get("/observations/aws/hour", self.serve)
        runner = web.AppRunner(app)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Isolated precipitation test", "country": "IS"}},
            self.hass,
        )
        session = ClientSession()
        self.addAsyncCleanup(session.close)
        self.addAsyncCleanup(self.hass.async_stop, force=True)

        def coordinator(*args):
            instance = RainCoordinator(*args)
            instance.now = lambda: self.wall
            instance.monotonic = lambda: self.mono
            instance.jitter = lambda: 0
            return instance

        for item in (
            patch(
                "custom_components.vedur_is.api.BASE_URL", f"http://127.0.0.1:{port}"
            ),
            patch(
                "custom_components.vedur_is.async_get_clientsession",
                return_value=session,
            ),
            patch(
                "custom_components.vedur_is.station_runtime.RainCoordinator",
                side_effect=coordinator,
            ),
        ):
            item.start()
            self.addCleanup(item.stop)

    async def serve(self, request):
        self.requests.append(dict(request.query))
        return web.json_response(self.body, status=self.status, headers=self.headers)

    async def flow(self, station_id):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "feeds"}
        )
        form = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "rain"}
        )
        return await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"station_id": str(station_id)}
        )

    async def setup_entry(self, station_id=1474):
        result = await self.flow(station_id)
        self.assertEqual(result["type"], "create_entry")
        self.entry = result["result"]
        await self.hass.async_block_till_done()
        self.ids = {
            entry.unique_id.removeprefix(f"rain_{station_id}_"): entry.entity_id
            for entry in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }
        self.assertEqual(set(self.ids), {"hourly_precipitation", "rain_status"})

    @property
    def value(self):
        return self.hass.states.get(self.ids["hourly_precipitation"])

    @property
    def diagnostic(self):
        return self.hass.states.get(self.ids["rain_status"])

    @property
    def coordinator(self):
        return self.entry.runtime_data

    def advance(self, minutes):
        self.wall += minutes * 60
        self.mono += minutes * 60

    async def test_reykjavik_lookup_does_not_change_measurement_identity(self):
        example = CAPTURE["reykjavik"]
        self.wall = stamp(example["time"]).timestamp() + 20 * 60
        self.body = [example]
        await self.setup_entry(1)
        self.assertEqual(
            self.requests,
            [{
                "station_id": "1470", "parameters": "basic",
                "day_from": "2026-12-16", "day_to": "2026-12-16",
            }],
        )
        self.assertEqual(float(self.value.state), example["r"])
        self.assertEqual(self.value.attributes["station_id"], 1470)
        self.assertEqual(self.value.attributes["measurement_station_id"], 1470)
        period_end = self.value.attributes["period_end"]

        self.advance(60)
        self.body = [dict(example, station=1, time="2026-12-16T01:00:00")]
        await self.coordinator.async_refresh()
        self.assertEqual(self.requests[-1]["station_id"], "1470")
        self.assertEqual(self.diagnostic.attributes["latest_result"], "wrong_station")
        self.assertEqual(self.value.attributes["period_end"], period_end)

    async def test_wet_capture_to_ha_and_sparse_polling(self):
        await self.setup_entry()
        self.assertEqual(
            self.requests,
            [{
                "station_id": "1474", "parameters": "basic",
                "day_from": "2026-12-12", "day_to": "2026-12-12",
            }],
        )
        self.assertEqual(float(self.value.state), WET["r"])
        attrs = self.value.attributes
        self.assertEqual(attrs["unit_of_measurement"], "mm")
        self.assertEqual(attrs["device_class"], "precipitation")
        self.assertNotIn("state_class", attrs)
        self.assertEqual(attrs["source_product"], RAIN_SOURCE)
        self.assertEqual(attrs["source_field"], "r")
        self.assertEqual(attrs["station_id"], 1474)
        self.assertEqual(attrs["period_start"], "2026-12-12T21:00:00+00:00")
        self.assertEqual(attrs["period_end"], WET_END.isoformat())
        self.assertEqual(attrs["expires_at"], "2026-12-12T23:30:00+00:00")
        self.advance(59)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.diagnostic.state, "current")

    async def test_missing_next_hour_expires_and_recovers_with_real_zero(self):
        await self.setup_entry()
        self.advance(60)
        self.body = hour(1, count_measurements=5)
        await self.coordinator.async_refresh()
        self.assertEqual(self.diagnostic.state, "retained")
        self.assertEqual(self.diagnostic.attributes["period_end"], WET_END.isoformat())
        self.assertEqual(
            self.diagnostic.attributes["requested_period_end"],
            "2026-12-12T23:00:00+00:00",
        )
        self.assertEqual(float(self.value.state), WET["r"])
        self.advance(10)
        self.coordinator._clock_changed(None)
        self.assertEqual(self.diagnostic.state, "stale")
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(len(self.requests), 2)
        self.advance(5)
        self.body = hour(1, r=0)
        await self.coordinator.async_refresh()
        self.assertEqual(float(self.value.state), 0)
        self.assertEqual(self.diagnostic.state, "current")
        self.assertEqual(
            self.value.attributes["period_end"], "2026-12-12T23:00:00+00:00"
        )
        self.assertEqual(len(self.requests), 3)

    async def test_http_200_with_provider_error_is_unavailable_not_zero(self):
        self.body = {"status": 404, "detail": "No observations found for station"}
        await self.setup_entry()
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(self.diagnostic.state, "error")
        self.assertEqual(self.diagnostic.attributes["latest_result"], "provider_error")

    async def test_null_even_with_six_measurements_is_unavailable(self):
        self.body = hour(r=None)
        await self.setup_entry()
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(self.diagnostic.state, "missing")
        self.assertEqual(
            self.diagnostic.attributes["partial_coverage"]["count_measurements"], 6
        )
        self.advance(15)
        self.body = hour(r=0)
        await self.coordinator.async_refresh()
        self.assertEqual(self.requests, [self.requests[0]] * 2)
        self.assertEqual(float(self.value.state), 0)
        self.assertEqual(self.value.attributes["period_end"], WET_END.isoformat())
        self.assertIsNone(self.diagnostic.attributes["partial_coverage"])

    async def test_partial_hour_recovers_on_last_bounded_retry(self):
        self.body = hour(count_measurements=5)
        await self.setup_entry()
        self.advance(15)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(
            self.diagnostic.attributes["partial_coverage"]["count_measurements"], 5
        )
        self.advance(14)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.advance(1)
        self.body = [WET]
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(float(self.value.state), WET["r"])
        self.assertEqual(self.value.attributes["period_end"], WET_END.isoformat())
        self.advance(10)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 3)

    async def test_empty_hour_has_no_third_request(self):
        self.body = []
        await self.setup_entry()
        self.advance(15)
        await self.coordinator.async_refresh()
        self.advance(15)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.value.state, "unavailable")

    async def test_backoff_and_wrong_window_do_not_refresh_old_hour(self):
        await self.setup_entry()
        self.advance(60)
        self.status = 503
        self.headers = {"Retry-After": "1800"}
        await self.coordinator.async_refresh()
        self.assertEqual(self.diagnostic.attributes["latest_result"], "http_503")
        self.advance(15)
        self.coordinator._clock_changed(None)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.value.state, "unavailable")
        self.advance(15)
        self.status = 200
        self.headers = {}
        # The original 22:00 row is still being served for the 23:00 request.
        await self.coordinator.async_refresh()
        self.assertEqual(
            self.diagnostic.attributes["latest_result"], "omitted"
        )
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(self.diagnostic.attributes["period_end"], WET_END.isoformat())

    async def test_duplicate_unsupported_station_and_reload(self):
        await self.setup_entry()
        duplicate = await self.flow(1474)
        self.assertEqual(duplicate["reason"], "already_configured")
        with self.assertRaises(InvalidData):
            await self.flow(31475)
        self.assertTrue(
            await self.hass.config_entries.async_reload(self.entry.entry_id)
        )
        await self.hass.async_block_till_done()
        self.assertEqual(float(self.value.state), WET["r"])
        self.assertEqual(
            self.value.attributes["expires_at"], "2026-12-12T23:30:00+00:00"
        )
        self.assertEqual(len(self.requests), 1)
        self.advance(70)
        self.coordinator._clock_changed(None)
        self.assertEqual(self.value.state, "unavailable")
        coordinator = self.coordinator
        self.assertTrue(
            await self.hass.config_entries.async_unload(self.entry.entry_id)
        )
        self.assertTrue(coordinator._stopped)

    async def test_persistent_partial_hour_stops_after_bounded_retries(self):
        self.body = hour(count_measurements=5)
        await self.setup_entry()
        self.advance(15)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0], self.requests[1])
        self.advance(30)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(self.requests[0], self.requests[2])
        self.assertEqual(self.value.state, "unavailable")
        self.advance(14)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 3)
        self.advance(1)
        self.body = hour(1, r=0)
        await self.coordinator.async_refresh()
        self.assertEqual(
            self.diagnostic.attributes["requested_period_end"],
            "2026-12-12T23:00:00+00:00",
        )
        self.assertEqual(float(self.value.state), 0)
