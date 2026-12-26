"""Actual loopback HTTP -> config entry -> HA weather action, offline."""

import asyncio
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from tests.test_forecast import HA_AVAILABLE, START, payload, synthetic
from tests.test_forecast_horizon import CAPTURES as HORIZON_CAPTURES
from tests.test_forecast_summary import CAPTURE as STATION_CAPTURE

if HA_AVAILABLE:
    from aiohttp import ClientSession, web
    from homeassistant import bootstrap, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    from custom_components.vedur_is.forecast_api import FORECAST_URL, STATION_URL
    from tests.saved_entries import add_saved_entry

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = json.loads(
    (ROOT / "tests/fixtures/forecast-precipitation-evidence.json").read_text()
)["archive"]["wet_ig_1h"]
POST_LAUNCH = json.loads(
    (ROOT / "tests/fixtures/post-launch-forecast.json").read_text()
)
POST_LAUNCH_EXPIRY = json.loads(
    (ROOT / "tests/fixtures/post-launch-forecast-expiry.json").read_text()
)
DIRECT_STATIONS = json.loads(
    (ROOT / "tests/fixtures/direct-forecast-admission.json").read_text()
)


@unittest.skipUnless(HA_AVAILABLE, "Run inside the pinned HA container")
class ForecastRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # HTTP pacing has dedicated tests; these fixtures force refreshes.
        pacing = patch("custom_components.vedur_is.api.HOST_REQUEST_SPACING", 0)
        pacing.start()
        self.addCleanup(pacing.stop)
        self.temp = tempfile.TemporaryDirectory()
        Path(self.temp.name, "custom_components").symlink_to(
            ROOT / "custom_components", target_is_directory=True
        )
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.hass.config.time_zone = "Atlantic/Reykjavik"
        self.response = copy.deepcopy(payload(CAPTURE["previous"], CAPTURE["point"]))
        self.status, self.headers, self.raw, self.block = 200, {}, None, None
        self.requests = []
        self.station_requests = []
        self.station_response = copy.deepcopy(STATION_CAPTURE["station"])
        self.station_status = 200
        self.station_headers = {}
        self.station_started = asyncio.Event()
        app = web.Application()
        forecast_path = urlsplit(POST_LAUNCH["url"]).path
        app.router.add_get(forecast_path, self.serve)
        station_path = urlsplit(STATION_URL).path
        app.router.add_get(station_path, self.serve_station)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.url_patch = patch(
            "custom_components.vedur_is.forecast_api.FORECAST_URL",
            f"http://127.0.0.1:{port}{forecast_path}",
        )
        self.url_patch.start()
        station_patch = patch(
            "custom_components.vedur_is.forecast_api.STATION_URL",
            f"http://127.0.0.1:{port}{station_path}",
        )
        station_patch.start()
        self.addCleanup(station_patch.stop)
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Forecast test", "country": "IS"}}, self.hass
        )
        self.session = ClientSession()
        self.session_patch = patch(
            "custom_components.vedur_is.async_get_clientsession",
            return_value=self.session,
        )
        self.session_patch.start()
        self.entries = []
        # Preserve real source timestamps; only the receiving clock is replayed.
        self.clock_patch = patch(
            "custom_components.vedur_is.forecast_coordinator.datetime"
        )
        self.clock = self.clock_patch.start()
        self.wall = START
        self.clock.now.side_effect = lambda *_: self.wall

    async def asyncTearDown(self):
        if self.block:
            self.block.set()
        await self.hass.async_stop(force=True)
        await self.runner.cleanup()
        await self.session.close()
        self.clock_patch.stop()
        self.session_patch.stop()
        self.url_patch.stop()
        self.temp.cleanup()

    async def serve(self, request):
        self.requests.append(dict(request.query))
        if self.block:
            await self.block.wait()
        if self.raw is not None:
            return web.Response(body=self.raw, status=self.status, headers=self.headers)
        return web.json_response(
            self.response, status=self.status, headers=self.headers
        )

    async def serve_station(self, request):
        self.station_requests.append(dict(request.query))
        self.station_started.set()
        if self.block:
            await self.block.wait()
        return web.json_response(
            self.station_response,
            status=self.station_status,
            headers=self.station_headers,
        )

    async def setup_entry(self, sid="1470"):
        self.entry = await add_saved_entry(
            self.hass,
            f"forecast_pilot_{sid}",
            {"forecast_pilot": 1, "station_id": int(sid)},
        )
        self.entries.append(self.entry)
        await self.hass.async_block_till_done()
        self.c = self.entry.runtime_data
        self.c.jitter = lambda: 0
        self.mono = self.hass.loop.time()
        self.c.monotonic = lambda: self.mono
        entities = er.async_entries_for_config_entry(
            er.async_get(self.hass), self.entry.entry_id
        )
        self.assertEqual(len(entities), 2)
        self.entity_id = next(e.entity_id for e in entities if e.domain == "weather")
        self.status_id = next(e.entity_id for e in entities if e.domain == "sensor")
        self.entity = self.hass.data["weather"].get_entity(self.entity_id)

    def state(self):
        return self.hass.states.get(self.entity_id)

    async def forecasts(self, kind="hourly"):
        result = await self.hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": self.entity_id, "type": kind},
            blocking=True,
            return_response=True,
        )
        return result[self.entity_id]["forecast"]

    async def fetch(self):
        self.c.gate.next_allowed = 0
        await self.c.async_refresh()
        await self.hass.async_block_till_done()

    async def advance(self, seconds):
        self.wall += timedelta(seconds=seconds)
        self.mono += seconds
        self.c._tick()
        await self.hass.async_block_till_done()

    async def test_captured_http_to_forecast_service_with_labelled_condition(self):
        await self.setup_entry()
        self.assertEqual(self.state().state, "rainy")
        self.assertEqual(
            self.state().attributes["condition_source"], "vedur_is_forecast"
        )
        self.assertEqual(self.state().attributes["condition_station_id"], 1470)
        self.assertEqual(self.state().attributes["condition_raw"], "LightRain")
        self.assertEqual(
            self.state().attributes["condition_time"], "2026-11-02T00:00:00+00:00"
        )
        self.assertNotIn("temperature", self.state().attributes)
        self.assertNotIn("pressure", self.state().attributes)
        self.assertEqual(self.state().attributes["data_kind"], "forecast_only")
        self.assertIsNone(self.state().attributes["model_issue_time"])
        self.assertEqual(self.requests, [{"stationId": "1470"}])
        rows = await self.forecasts()
        self.assertEqual(len(rows), 2)
        self.assertNotIn("precipitation", rows[0])
        self.assertEqual(rows[1]["precipitation"], 0.2)
        self.assertEqual(rows[1]["temperature"], 9)
        self.assertEqual(rows[1]["condition"], "rainy")
        self.assertEqual(rows[1]["datetime"], "2026-11-02T01:00:00+00:00")
        self.assertEqual(rows[1]["pressure"], 1026)
        self.assertEqual(self.state().attributes["pressure_unit"], "hPa")
        self.assertNotIn("wind_gust_speed", rows[1])
        self.assertNotIn("precipitation_probability", rows[1])
        self.assertIn("preceding hour", self.state().attributes["precipitation_period"])
        for kind in ("daily", "twice_daily"):
            with self.assertRaises(HomeAssistantError):
                await self.forecasts(kind)
        self.assertEqual(len(self.requests), 1, "Forecast actions must use cache")

    async def test_weather_icon_changes_as_forecast_time_passes_without_a_fetch(self):
        self.wall = START + timedelta(minutes=80)
        self.response = synthetic()
        self.response["today"][0]["icon"] = "ClearSkyNight"
        await self.setup_entry()
        rows = await self.forecasts()
        self.assertEqual(self.state().state, "clear-night")
        self.assertEqual(
            self.state().attributes["condition_time"], "2026-11-02T00:00:00+00:00"
        )

        await self.advance(11 * 60)
        self.assertEqual(self.state().state, "rainy")
        self.assertEqual(
            self.state().attributes["condition_time"], "2026-11-02T01:00:00+00:00"
        )
        self.assertEqual(await self.forecasts(), rows)
        self.assertEqual(len(self.requests), 1)

    async def test_weather_stays_unknown_when_near_term_forecast_icon_is_missing(self):
        self.response = synthetic()
        self.response["today"][0]["icon"] = None
        await self.setup_entry()
        self.assertEqual(self.state().state, "unknown")
        self.assertNotIn("condition_source", self.state().attributes)
        self.assertTrue(await self.forecasts())

    async def test_post_launch_capture_through_http_and_ha_hourly_action(self):
        self.assertEqual(f"{FORECAST_URL}?stationId=1474", POST_LAUNCH["url"])
        self.wall = datetime.fromisoformat(POST_LAUNCH["received_utc"])
        self.raw = POST_LAUNCH["raw_body"].encode()
        self.assertEqual(sha256(self.raw).hexdigest(), POST_LAUNCH["sha256"])
        await self.setup_entry("1474")

        rows = await self.forecasts()
        self.assertEqual(self.requests, [{"stationId": "1474"}])
        self.assertEqual(rows[0]["datetime"], "2026-11-22T23:00:00+00:00")
        self.assertEqual(rows[0]["condition"], "rainy")
        self.assertEqual(rows[0]["temperature"], 6)
        self.assertEqual(rows[0]["pressure"], 1002)
        self.assertNotIn("precipitation", rows[0])
        self.assertEqual(rows[1]["datetime"], "2026-11-23T00:00:00+00:00")
        self.assertEqual(rows[1]["precipitation"], 3.3)
        self.assertEqual(self.state().state, "rainy")

    async def test_new_fixed_stations_use_their_own_captured_forecasts(self):
        self.wall = datetime.fromisoformat("2026-11-27T09:40:00+00:00")
        for capture, amount, condition in zip(
            DIRECT_STATIONS, (0, 0.2), ("partlycloudy", "rainy"), strict=True
        ):
            sid = capture["station"]
            with self.subTest(station=sid):
                self.response = {"today": capture["today_excerpt"], "nextDays": []}
                await self.setup_entry(str(sid))
                rows = await self.forecasts()
                self.assertEqual(self.requests[-1], {"stationId": str(sid)})
                self.assertEqual(self.state().attributes["forecast_station_id"], sid)
                self.assertEqual(self.state().state, condition)
                self.assertNotIn("wind_speed", self.state().attributes)
                self.assertEqual(len(rows), 3)
                self.assertNotIn("precipitation", rows[0])
                self.assertEqual(rows[1]["datetime"], "2026-11-27T11:00:00+00:00")
                self.assertEqual(
                    rows[1]["temperature"], capture["today_excerpt"][1]["temperature"]
                )
                self.assertEqual(
                    rows[1]["pressure"], capture["today_excerpt"][1]["pressure"]
                )
                self.assertEqual(rows[1]["precipitation"], amount)
        self.assertEqual(len(self.requests), 2)

    async def test_captured_post_launch_content_expiry_and_recovery(self):
        first, unchanged, revised = POST_LAUNCH_EXPIRY
        for capture in POST_LAUNCH_EXPIRY:
            self.assertEqual(
                sha256(capture["raw_body"].encode()).hexdigest(),
                capture["decoded_sha256"],
            )
        self.wall = datetime.fromisoformat(first["received_utc"])
        self.raw = first["raw_body"].encode()
        await self.setup_entry("1474")
        self.assertEqual(len(await self.forecasts()), 99)

        self.wall = datetime.fromisoformat(unchanged["received_utc"])
        self.raw = unchanged["raw_body"].encode()
        await self.fetch()
        diagnostic = self.hass.states.get(self.status_id)
        self.assertEqual(self.state().state, "rainy")
        self.assertEqual(diagnostic.state, "available")
        self.assertEqual(diagnostic.attributes["last_result"], "success")
        self.assertEqual(self.c.view.last_success_at, self.wall)
        self.assertTrue(await self.forecasts())

        self.wall = datetime.fromisoformat(revised["received_utc"])
        self.raw = revised["raw_body"].encode()
        await self.fetch()
        self.assertEqual(self.hass.states.get(self.status_id).state, "available")
        self.assertEqual(self.c.view.content_changed_at, self.wall)
        self.assertEqual(len(await self.forecasts()), 97)

    async def test_complete_archived_revision_through_http_and_ha_hourly_action(self):
        first, second = HORIZON_CAPTURES
        self.wall = datetime.fromisoformat(first["received_utc"])
        self.raw = first["raw_body"].encode()
        await self.setup_entry("1474")
        rows = await self.forecasts()
        self.assertEqual(len(rows), 97)
        self.assertEqual(rows[0]["temperature"], -6)
        self.assertNotIn("precipitation", rows[0])
        self.assertEqual(rows[66]["datetime"], "2026-11-17T21:00:00+00:00")
        self.assertEqual(rows[67]["datetime"], "2026-11-18T00:00:00+00:00")
        self.assertEqual(rows[67]["temperature"], -6)
        self.assertNotIn("precipitation", rows[67])
        self.assertNotIn("humidity", rows[67])
        self.assertEqual(rows[-1]["datetime"], "2026-11-22T18:00:00+00:00")
        updates = []
        unsubscribe = self.entity.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsubscribe)
        await self.advance(
            (datetime.fromisoformat(second["received_utc"]) - self.wall).total_seconds()
        )
        self.raw = second["raw_body"].encode()
        await self.fetch()
        rows = await self.forecasts()
        self.assertEqual(len(rows), 99)
        self.assertEqual(rows[0]["temperature"], -5)
        self.assertEqual(rows[0]["humidity"], 62)
        self.assertEqual(rows[69]["datetime"], "2026-11-18T00:00:00+00:00")
        self.assertEqual(rows[70]["datetime"], "2026-11-18T03:00:00+00:00")
        self.assertTrue(all("precipitation" not in point for point in rows[70:]))
        self.assertEqual(rows[-2]["datetime"], "2026-11-22T12:00:00+00:00")
        self.assertEqual(rows[-1]["datetime"], "2026-11-22T18:00:00+00:00")
        self.assertEqual(updates[-1], rows)
        self.assertEqual(self.state().state, "cloudy")
        self.assertIsNone(self.state().attributes["model_issue_time"])
        self.assertEqual(self.state().attributes["forecast_models"], ["ecm-is", "ig"])
        self.assertEqual(len(self.requests), 2)

    async def enable_station_forecasts(self):
        self.wall = datetime.fromisoformat(STATION_CAPTURE["received_utc"])
        self.response = STATION_CAPTURE["chart"]
        await self.setup_entry("1474")
        self.c.api._clock = lambda: self.mono
        manager = self.hass.config_entries.options
        form = await manager.async_init(self.entry.entry_id)
        self.assertEqual(form["step_id"], "init")
        result = await manager.async_configure(
            form["flow_id"], {"enable_derived_forecasts": True}
        )
        self.assertEqual(result["type"], "create_entry")
        await self.hass.async_block_till_done()

    async def test_station_actions_share_one_request_and_keep_hourly_independent(self):
        await self.enable_station_forecasts()
        self.assertIs(self.entry.runtime_data, self.c)
        self.assertIn("noon and midnight", self.state().attributes["attribution"])
        hourly = await self.forecasts()
        self.assertEqual(self.station_requests, [])
        daily, twice = await asyncio.gather(
            self.forecasts("daily"), self.forecasts("twice_daily")
        )
        self.assertEqual(daily[0]["datetime"], "2026-11-23T00:00:00+00:00")
        self.assertNotIn("precipitation", daily[0])
        self.assertEqual(daily[-1]["precipitation"], 5.5)
        self.assertEqual(daily[-1]["temperature"], 2)
        self.assertEqual(daily[-1]["templow"], -6)
        self.assertEqual(twice[0]["datetime"], "2026-11-24T00:00:00+00:00")
        self.assertFalse(twice[0]["is_daytime"])
        self.assertTrue(twice[1]["is_daytime"])
        self.assertEqual(twice[1]["temperature"], -2)
        self.assertNotIn("templow", twice[1])
        self.assertNotIn("precipitation", twice[-1])
        self.assertEqual(await self.forecasts(), hourly)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.station_requests, [{"stationId": "1474"}])

        updates = {}
        for kind in ("daily", "twice_daily"):
            updates[kind] = []
            self.addCleanup(
                self.entity.async_subscribe_forecast(kind, updates[kind].append)
            )
        # New station values must reach subscribers even on an unchanged chart.
        self.station_response["dailyForecasts"][-1]["highestTemperature"] = 4
        await self.advance(901)
        await self.fetch()
        await asyncio.wait_for(self.entity._notify_task, timeout=5)
        for kind in updates:
            self.assertEqual(updates[kind][-1], await self.forecasts(kind))
        self.assertEqual(updates["daily"][-1][-1]["temperature"], 4)
        self.assertEqual(len(self.station_requests), 2)
        self.assertEqual(len(self.requests), 2)

        manager = self.hass.config_entries.options
        form = await manager.async_init(self.entry.entry_id)
        await manager.async_configure(
            form["flow_id"], {"enable_derived_forecasts": False}
        )
        await self.hass.async_block_till_done()
        self.assertNotIn("noon and midnight", self.state().attributes["attribution"])
        for kind in updates:
            self.assertIsNone(updates[kind][-1])
            with self.assertRaises(HomeAssistantError):
                await self.forecasts(kind)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(len(self.station_requests), 2)

    async def test_station_failure_respects_retry_after_without_losing_hourly(self):
        await self.enable_station_forecasts()
        self.assertTrue(await self.entity.async_forecast_daily())
        await self.advance(901)
        self.station_status = 503
        self.station_headers = {"Retry-After": "1200"}
        self.assertIsNone(await self.entity.async_forecast_daily())
        self.station_status = 200
        await self.advance(601)
        self.assertIsNone(await self.entity.async_forecast_twice_daily())
        self.assertEqual(len(self.station_requests), 2)
        self.assertTrue(await self.forecasts("hourly"))
        await self.advance(600)
        self.assertTrue(await self.entity.async_forecast_daily())
        self.assertEqual(len(self.station_requests), 3)
        self.assertEqual(len(self.requests), 1)

    async def test_old_station_response_is_discarded_after_location_change(self):
        await self.enable_station_forecasts()
        self.block = asyncio.Event()
        request = asyncio.create_task(self.entity.async_forecast_daily())
        await asyncio.wait_for(self.station_started.wait(), timeout=5)
        # A moving location can lose its selection while the HTTP call is pending.
        try:
            self.entity.coordinator = None
            self.block.set()
            self.assertIsNone(await request)
        finally:
            self.entity.coordinator = self.c

    async def test_complete_capture_synthetic_missing_rain_stays_unknown_not_zero(self):
        from datetime import datetime

        capture = HORIZON_CAPTURES[1]
        self.wall = datetime.fromisoformat(capture["received_utc"])
        self.response = json.loads(capture["raw_body"])
        # Synthetic mutation: every duplicate of the same point must agree.
        target = self.response["nextDays"][1]["time"]
        for key in ("today", "nextDays"):
            for row in self.response[key]:
                if row["time"] == target:
                    row["precipitation"] = None
        await self.setup_entry("1474")
        rows = await self.forecasts()
        self.assertEqual(len(rows), 99)
        self.assertNotIn("precipitation", rows[1])
        self.assertEqual(rows[2]["precipitation"], 0)
        self.assertIsNotNone(rows[1]["temperature"])

    async def test_recent_success_keeps_unchanged_hourly_forecast_available(
        self,
    ):
        from datetime import datetime

        capture = HORIZON_CAPTURES[1]
        self.wall = datetime.fromisoformat(capture["received_utc"])
        self.response = json.loads(capture["raw_body"])
        await self.setup_entry("1474")
        updates = []
        unsubscribe = self.entity.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsubscribe)
        for _ in range(16):
            await self.advance(900)
            for row in self.response["nextDays"]:
                if row["model"] == "ecm-is":
                    row["temperature"] += 1
            await self.fetch()
        self.assertEqual(self.state().state, "cloudy")
        self.assertIsNotNone(updates[-1])
        diagnostic = self.hass.states.get(self.status_id)
        self.assertEqual(diagnostic.attributes["last_result"], "success")
        # A change to the hourly series updates the diagnostic.
        for row in self.response["nextDays"]:
            if row["model"] == "ig" and row["time"] == "2026-11-18T00:00:00":
                row["temperature"] += 1
        await self.fetch()
        self.assertEqual(self.state().state, "cloudy")
        self.assertTrue(await self.forecasts())

    async def test_user_unit_overrides_are_converted_by_ha(self):
        await self.setup_entry()
        er.async_get(self.hass).async_update_entity_options(
            self.entity_id,
            "weather",
            {
                "temperature_unit": "°F",
                "wind_speed_unit": "m/s",
                "precipitation_unit": "in",
                "pressure_unit": "kPa",
            },
        )
        await self.hass.async_block_till_done()
        rows = await self.forecasts()
        self.assertAlmostEqual(rows[1]["pressure"], 102.6)
        self.assertEqual(self.state().attributes["pressure_unit"], "kPa")
        # HA defaults to whole-degree precision for Fahrenheit weather forecasts.
        self.assertEqual(rows[1]["temperature"], 48)
        self.assertEqual(rows[1]["wind_speed"], 6)
        self.assertEqual(rows[1]["precipitation"], 0.01)

    async def test_failure_retains_then_expires_and_notifies_without_network(self):
        await self.setup_entry()
        updates = []
        unsubscribe = self.entity.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsubscribe)
        self.status = 503
        await self.fetch()
        self.assertEqual(self.state().attributes["data_status"], "retained")
        before = len(self.requests)
        await self.advance(3601)
        self.assertEqual(self.state().state, "unavailable")
        self.assertIsNone(updates[-1])
        self.assertEqual(len(self.requests), before)
        self.assertIsNone(await self.entity.async_forecast_hourly())

    async def test_null_revision_removes_rain_not_zero_and_not_prior_value(self):
        await self.setup_entry()
        self.response["today"][1]["precipitation"] = None
        self.response["today"][1]["temperature"] = None
        await self.fetch()
        row = (await self.forecasts())[1]
        self.assertNotIn("precipitation", row)
        self.assertIsNone(row["temperature"])
        self.assertEqual(row["condition"], "rainy")

    async def test_http_200_provider_error_malformed_and_large_body(self):
        await self.setup_entry()
        for body, reason in (
            (b'{"status":404}', "provider_error"),
            (b"{", "invalid_json"),
            (b" " * (2 * 1024 * 1024 + 1), "response_too_large"),
        ):
            self.raw = body
            await self.fetch()
            self.assertEqual(self.state().attributes["last_result"], reason)
            self.assertEqual(self.state().attributes["data_status"], "retained")

    async def test_retry_after_gate_survives_reload_identity_stable(self):
        await self.setup_entry()
        original_id = self.entity_id
        self.status, self.headers = 429, {"Retry-After": "7200"}
        await self.fetch()
        self.assertGreaterEqual(self.c.gate.next_allowed, self.mono + 7200)
        count = len(self.requests)
        await self.c.async_refresh()
        self.assertEqual(len(self.requests), count)
        old = self.c
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertTrue(old._stopped)
        self.assertFalse(old.listeners)
        self.assertEqual(len(self.requests), count)
        self.assertEqual(self.hass.states.get(original_id).state, "rainy")
        self.assertIs(self.entry.runtime_data.gate, old.gate)

    async def test_final_owner_reload_preserves_forecast_until_original_expiry(self):
        self.response = synthetic()
        await self.setup_entry()
        initial_change = self.state().attributes["content_changed_at"]
        self.c.gate.next_allowed = self.mono + 60
        request_count = len(self.requests)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(len(self.requests), request_count)
        self.c = self.entry.runtime_data
        self.assertEqual(self.state().state, "rainy")
        self.assertEqual(self.c.view.last_success_at, self.wall)
        self.wall += timedelta(hours=1, seconds=1)
        self.c._tick()
        diagnostic = self.hass.states.get(self.status_id)
        self.assertEqual(diagnostic.state, "expired")
        self.assertEqual(self.state().state, "unavailable")
        self.assertNotIn("condition_source", self.state().attributes)
        self.assertEqual(diagnostic.attributes["expiry_reason"], "check_overdue")
        self.assertEqual(diagnostic.attributes["content_changed_at"], initial_change)

        self.response["today"][4]["temperature"] += 1
        await self.fetch()
        self.assertEqual(self.state().state, "rainy")
        self.assertTrue(await self.forecasts())

    async def test_concurrent_refresh_single_request_and_unload_cancels(self):
        await self.setup_entry()
        self.block = asyncio.Event()
        self.c.gate.next_allowed = 0
        tasks = [asyncio.create_task(self.c.async_refresh()) for _ in range(3)]
        for _ in range(100):
            if len(self.requests) == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(len(self.requests), 2)
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(self.c._stopped)
        self.assertTrue(self.c._poll.cancelled())
        self.assertFalse(self.c.listeners)
        self.assertGreater(self.c.gate.next_allowed, self.mono)

    async def test_empty_station_does_not_borrow_other_entry(self):
        await self.setup_entry()
        first_id = self.entity_id
        self.response = {"today": [], "nextDays": []}
        await self.setup_entry("31475")
        self.assertEqual(self.state().state, "unavailable")
        self.assertEqual(self.hass.states.get(self.status_id).state, "missing")
        self.assertEqual(self.hass.states.get(first_id).state, "rainy")

    async def test_clock_and_horizon_updates_refresh_subscribers(self):
        self.response = synthetic()
        await self.setup_entry()
        updates = []
        unsubscribe = self.entity.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsubscribe)
        await self.advance(1800)
        await self.fetch()
        await self.advance(1801)
        self.assertEqual(updates[-1][0]["datetime"], "2026-11-02T01:00:00+00:00")
        await self.advance(14400)
        self.assertEqual(self.state().state, "unavailable")
        self.wall = START
        self.c._tick()
        self.assertIsNone(await self.entity.async_forecast_hourly())

    async def test_timeout_and_recovery_use_same_station(self):
        await self.setup_entry()
        self.block = asyncio.Event()
        with patch("custom_components.vedur_is.api.REQUEST_TIMEOUT", 0.02):
            await self.fetch()
        self.assertEqual(self.state().attributes["last_result"], "timeout")
        self.block.set()
        await self.fetch()
        self.assertEqual(self.state().attributes["data_status"], "available")
        self.assertTrue(all(r == {"stationId": "1470"} for r in self.requests))

    async def test_model_gap_keeps_later_forecast_without_rain_expansion(self):
        self.response = synthetic()
        self.response["today"][2:] = [
            {
                **copy.deepcopy(self.response["today"][2]),
                "time": "2026-11-02T05:00:00",
                "model": "ecm-is",
            }
        ]
        await self.setup_entry()
        rows = await self.forecasts()
        self.assertEqual(
            [row["datetime"] for row in rows],
            [f"2026-11-02T{hour}:00:00+00:00" for hour in ("00", "01", "05")],
        )
        self.assertNotIn("precipitation", rows[-1])

    async def test_initial_failure_exposes_diagnostics_then_recovers(self):
        self.status = 503
        await self.setup_entry()
        self.assertEqual(self.state().state, "unavailable")
        diagnostic = self.hass.states.get(self.status_id)
        self.assertEqual(diagnostic.state, "error")
        self.assertEqual(diagnostic.attributes["last_result"], "http_503")
        self.status = 200
        await self.fetch()
        self.assertEqual(self.state().state, "rainy")
        self.assertEqual(self.hass.states.get(self.status_id).state, "available")

    async def test_schema_error_retains_and_empty_withdraws(self):
        await self.setup_entry()
        self.response = {"today": "bad", "nextDays": []}
        await self.fetch()
        self.assertEqual(self.hass.states.get(self.status_id).state, "retained")
        self.response = {"today": [], "nextDays": []}
        await self.fetch()
        self.assertEqual(self.state().state, "unavailable")
        self.assertEqual(self.hass.states.get(self.status_id).state, "missing")
        self.assertEqual(self.c.gate.failures, 0)

    async def test_error_backoff_is_bounded_and_actions_cannot_bypass_it(self):
        await self.setup_entry()
        self.status = 502
        for expected in (300, 600, 900, 900):
            await self.fetch()
            self.assertAlmostEqual(self.c.gate.next_allowed - self.mono, expected)
        count = len(self.requests)
        await self.forecasts()
        await self.c.async_refresh()
        self.assertEqual(len(self.requests), count)
        self.status, self.headers, self.response = (
            200,
            {"Retry-After": "1800"},
            {"status": 500},
        )
        await self.fetch()
        self.assertAlmostEqual(self.c.gate.next_allowed - self.mono, 1800)

    async def test_unknown_condition_and_nulls_survive_native_to_ha_conversion(self):
        self.response["today"][1].update(
            icon="NotAReviewedCode", humidity=None, precipitation=None
        )
        await self.setup_entry()
        row = (await self.forecasts())[1]
        self.assertNotIn("condition", row)
        self.assertNotIn("humidity", row)
        self.assertNotIn("precipitation", row)
        self.assertEqual(row["temperature"], 9)

    async def test_other_consumer_survives_entry_unload_and_reload(self):
        from custom_components.vedur_is import station_runtime
        from custom_components.vedur_is.location import FORECASTS

        await self.setup_entry()
        lease = await station_runtime(self.hass).acquire(FORECASTS, 1470)
        original = self.c
        entity_id = self.entity_id
        self.assertIs(lease.coordinator, original)
        self.assertEqual(len(self.requests), 1)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertIs(self.entry.runtime_data, original)
        self.assertFalse(original._stopped)
        self.assertEqual(self.hass.states.get(entity_id).state, "rainy")
        self.assertEqual(len(self.requests), 1)
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        self.assertFalse(original._stopped)
        self.assertFalse(original.listeners, "Unloaded entities must unsubscribe")
        await self.fetch()
        self.assertEqual(len(self.requests), 2)
        await lease.release()
        self.assertTrue(original._stopped)

    async def test_platform_setup_failure_releases_ownership(self):
        from custom_components.vedur_is import station_runtime

        await self.setup_entry()
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        with patch.object(
            self.hass.config_entries,
            "async_forward_entry_setups",
            side_effect=RuntimeError("synthetic platform failure"),
        ):
            await self.hass.config_entries.async_setup(self.entry.entry_id)
        self.assertFalse(station_runtime(self.hass)._slots)
        self.assertTrue(self.entry.runtime_data._stopped)
        self.assertFalse(self.hass.data["vedur_is"]["station_leases"])

    async def test_failed_unload_does_not_release_live_entities(self):
        from custom_components.vedur_is import async_unload_entry, station_runtime

        await self.setup_entry()
        with patch.object(
            self.hass.config_entries, "async_unload_platforms", return_value=False
        ):
            self.assertFalse(await async_unload_entry(self.hass, self.entry))
        self.assertFalse(self.c._stopped)
        self.assertEqual(len(station_runtime(self.hass)._slots), 1)
        self.assertEqual(len(await self.forecasts()), 2)
