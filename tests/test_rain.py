"""Captured wet, dry and incomplete hours through the parser and a real HA entry."""

import json
import tempfile
import unittest
from copy import deepcopy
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
        RAIN,
        completed_hour,
        parse_precipitation,
    )
    from custom_components.vedur_is.rain_coordinator import RainCoordinator
    from custom_components.vedur_is.temperature import InvalidResponse

CAPTURE = json.loads((ROOT / "tests/fixtures/hourly-precipitation.json").read_text())


def stamp(value):
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


WET_END = stamp(CAPTURE["wet"]["end"])


def shift(body, hours):
    """Synthetic times for runtime transitions; amounts are left unchanged."""
    return [
        {
            **row,
            "observationTime": (
                stamp(row["observationTime"]) + timedelta(hours=hours)
            ).strftime("%Y-%m-%dT%H:%M:%S"),
        }
        for row in body
    ]


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class RainParserTests(unittest.TestCase):
    def test_captured_wet_dry_and_partial_hours(self):
        for case, result, expected in (
            ("wet", "value", 1.1),
            ("dry", "value", 0),
            ("unverified_zero", "null", None),
            ("partial", "missing_field", None),
        ):
            with self.subTest(case=case):
                example = CAPTURE[case]
                reading = parse_precipitation(example["body"], stamp(example["end"]))
                self.assertEqual(reading.time, stamp(example["end"]))
                self.assertEqual((reading.result, reading.value), (result, expected))

    def test_zero_needs_one_finite_nonnegative_counter_in_the_hour(self):
        example = CAPTURE["unverified_zero"]
        rows = deepcopy(example["body"])
        end = stamp(example["end"])
        rows[0].pop("accumulatedPrecipitation")
        self.assertIsNone(parse_precipitation(rows, end).value)
        for bad in (True, "0", -1, float("nan"), float("inf")):
            with self.subTest(counter=bad):
                rows[0]["accumulatedPrecipitation"] = bad
                self.assertIsNone(parse_precipitation(rows, end).value)
        rows[0]["accumulatedPrecipitation"] = 0
        self.assertEqual(parse_precipitation(rows, end).value, 0)

    def test_null_missing_and_empty_are_not_dry(self):
        rows = deepcopy(CAPTURE["dry"]["body"])
        end = stamp(CAPTURE["dry"]["end"])
        rows[1]["precipitation"] = None
        self.assertEqual(parse_precipitation(rows, end).result, "null")
        del rows[1]["precipitation"]
        self.assertEqual(parse_precipitation(rows, end).result, "missing_field")
        self.assertIsNone(parse_precipitation([], end).value)

    def test_captured_basar_five_zeros_are_not_an_hour_of_zero(self):
        example = json.loads(
            (ROOT / "tests/fixtures/basar-hourly-rain.json").read_text()
        )
        reading = parse_precipitation(example["body"], stamp(example["end"]))
        self.assertIsNone(reading.value)
        self.assertEqual(reading.result, "missing_field")
        self.assertEqual(
            dict(reading.source_context),
            {
                "received_amounts": 5,
                "missing_interval_ends": ("2026-12-04T17:10:00+00:00",),
            },
        )

    def test_invalid_rows_rejected(self):
        for field, value, reason in (
            ("station", 31475, "mixed_stations"),
            ("station", None, "invalid_station"),
            ("observationTime", "2026-11-25T17:00:00", "invalid_interval"),
            ("observationTime", "2026-11-25T18:10:00", "invalid_interval"),
            ("observationTime", "2026-11-25T17:50:00", "invalid_interval"),
            ("observationTime", "2026-11-25", "invalid_interval"),
            ("precipitation", -1, "invalid_precipitation"),
            ("precipitation", "0.2", "invalid_precipitation"),
            ("precipitation", True, "invalid_precipitation"),
            ("precipitation", float("nan"), "invalid_precipitation"),
            ("precipitation", float("inf"), "invalid_precipitation"),
        ):
            with self.subTest(field=field, value=value):
                rows = deepcopy(CAPTURE["wet"]["body"])
                rows[0][field] = value
                with self.assertRaisesRegex(InvalidResponse, reason):
                    parse_precipitation(rows, WET_END)
        huge = [dict(row, precipitation=1e308) for row in CAPTURE["wet"]["body"]]
        with self.assertRaisesRegex(InvalidResponse, "invalid_precipitation"):
            parse_precipitation(huge, WET_END)
        with self.assertRaisesRegex(InvalidResponse, "invalid_hour_end"):
            parse_precipitation([], WET_END + timedelta(minutes=10))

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
        self.body = CAPTURE["wet"]["body"]
        app = web.Application()
        app.router.add_get("/api/observations/detailsByHour/", self.serve)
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
                "custom_components.vedur_is.api.RAIN_URL",
                f"http://127.0.0.1:{port}/api/observations/detailsByHour/",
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
        self.wall = stamp(example["end"]).timestamp() + 20 * 60
        self.body = example["body"]
        await self.setup_entry(1)
        self.assertEqual(self.requests, [{"stationId": "1", "hour": example["end"]}])
        self.assertEqual(float(self.value.state), example["amount"])
        self.assertEqual(self.value.attributes["station_id"], 1)
        self.assertEqual(self.value.attributes["measurement_station_id"], 1470)
        period_end = self.value.attributes["period_end"]

        self.advance(60)
        self.body = shift(example["body"], 1)
        self.body[0]["station"] = 1
        await self.coordinator.async_refresh()
        self.assertEqual(self.requests[-1]["stationId"], "1")
        self.assertEqual(self.diagnostic.attributes["latest_result"], "mixed_stations")
        self.assertEqual(self.value.attributes["period_end"], period_end)

    async def test_wet_capture_to_ha_and_sparse_polling(self):
        await self.setup_entry()
        self.assertEqual(
            self.requests, [{"stationId": "1474", "hour": CAPTURE["wet"]["end"]}]
        )
        self.assertEqual(float(self.value.state), 1.1)
        attrs = self.value.attributes
        self.assertEqual(attrs["unit_of_measurement"], "mm")
        self.assertEqual(attrs["device_class"], "precipitation")
        self.assertNotIn("state_class", attrs)
        self.assertEqual(attrs["source_product"], RAIN)
        self.assertEqual(attrs["station_id"], 1474)
        self.assertEqual(attrs["period_start"], "2026-11-25T17:00:00+00:00")
        self.assertEqual(attrs["period_end"], WET_END.isoformat())
        self.assertEqual(attrs["expires_at"], "2026-11-25T19:30:00+00:00")
        self.advance(59)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.diagnostic.state, "current")

    async def test_missing_next_hour_expires_and_recovers_with_real_zero(self):
        await self.setup_entry()
        self.advance(60)
        self.body = shift(CAPTURE["partial"]["body"], 3)
        await self.coordinator.async_refresh()
        self.assertEqual(self.diagnostic.state, "retained")
        self.assertEqual(self.diagnostic.attributes["period_end"], WET_END.isoformat())
        self.assertEqual(
            self.diagnostic.attributes["requested_period_end"],
            "2026-11-25T19:00:00+00:00",
        )
        self.assertEqual(float(self.value.state), 1.1)
        self.advance(10)
        self.coordinator._clock_changed(None)
        self.assertEqual(self.diagnostic.state, "stale")
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(len(self.requests), 2)
        self.advance(5)
        self.body = shift(CAPTURE["dry"]["body"], -4)
        await self.coordinator.async_refresh()
        self.assertEqual(float(self.value.state), 0)
        self.assertEqual(self.diagnostic.state, "current")
        self.assertEqual(
            self.value.attributes["period_end"], "2026-11-25T19:00:00+00:00"
        )
        self.assertEqual(len(self.requests), 3)

    async def test_capture_of_http_200_with_json_404_is_unavailable_not_zero(self):
        self.body = CAPTURE["missing"]["body"]
        await self.setup_entry()
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(self.diagnostic.state, "missing")
        self.assertEqual(self.diagnostic.attributes["latest_result"], "omitted")

    async def test_zero_without_gauge_is_unavailable_then_recovers_on_retry(self):
        dry = shift(CAPTURE["dry"]["body"], -5)
        self.body = [dict(row, accumulatedPrecipitation=None) for row in dry]
        await self.setup_entry()
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(self.diagnostic.state, "missing")
        self.assertEqual(
            self.diagnostic.attributes["partial_coverage"]["reason"],
            "zero_without_gauge_counter",
        )
        self.advance(15)
        self.body = dry
        await self.coordinator.async_refresh()
        self.assertEqual(self.requests, [self.requests[0]] * 2)
        self.assertEqual(float(self.value.state), 0)
        self.assertEqual(self.value.attributes["period_end"], WET_END.isoformat())
        self.assertIsNone(self.diagnostic.attributes["partial_coverage"])

    async def test_partial_hour_recovers_on_last_bounded_retry(self):
        self.body = CAPTURE["wet"]["body"][:-1]
        await self.setup_entry()
        self.advance(15)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.value.state, "unavailable")
        self.assertEqual(
            self.diagnostic.attributes["partial_coverage"]["received_amounts"], 5
        )
        self.advance(14)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.advance(1)
        self.body = CAPTURE["wet"]["body"]
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(float(self.value.state), 1.1)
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
        # The original 18:00 body is still being served for the 19:00 request.
        await self.coordinator.async_refresh()
        self.assertEqual(
            self.diagnostic.attributes["latest_result"], "invalid_interval"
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
        self.assertEqual(float(self.value.state), 1.1)
        self.assertEqual(
            self.value.attributes["expires_at"], "2026-11-25T19:30:00+00:00"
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
        self.body = shift(CAPTURE["partial"]["body"], 2)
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
        self.body = shift(CAPTURE["dry"]["body"], -4)
        await self.coordinator.async_refresh()
        self.assertEqual(self.requests[3]["hour"], "2026-11-25T19:00:00")
        self.assertEqual(float(self.value.state), 0)
