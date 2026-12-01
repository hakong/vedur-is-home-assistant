"""Runtime contract tests. Run inside pinned HA, not against production."""

import asyncio
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

try:
    from aiohttp import ClientSession, web
    from homeassistant import bootstrap, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import InvalidData
    from homeassistant.helpers import entity_registry as er

    from custom_components.vedur_is.api import retry_seconds
    from custom_components.vedur_is.temperature import (
        InvalidResponse,
        Reading,
        parse_observations,
        parse_temperature,
    )
    from custom_components.vedur_is.temperature import (
        MeasurementState as TemperatureState,
    )
except ModuleNotFoundError as err:
    if err.name not in {"homeassistant", "aiohttp"}:
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]
STATION = {
    "station": 1474,
    "name": "Urridaholt",
    "type": "sj",
    "lat": 64.0711669922,
    "lon": -21.9106693268,
    "ele": 37,
    "owner": "IMO",
}


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class ContractTests(unittest.TestCase):
    def test_pressure_types_and_physical_domain(self):
        row = {"station": 1474, "time": "2026-11-14T10:00:00"}
        for key, field in (("p", "sea_level_pressure"), ("ps", "station_pressure")):
            for value in (None, True, "1000", float("nan"), float("inf"), 10**1000):
                result = parse_observations([dict(row, **{key: value})], 1474)[field]
                self.assertEqual(
                    result.result, "null" if value is None else "invalid_value"
                )
            for value in (0, -1):
                result = parse_observations([dict(row, **{key: value})], 1474)[field]
                self.assertEqual(result.result, "quality_rejected")
                self.assertEqual(result.raw_value, value)
            for value in (850.23, 1000, 1100):
                self.assertEqual(
                    parse_observations([dict(row, **{key: value})], 1474)[field].value,
                    value,
                )
            self.assertEqual(
                parse_observations([row], 1474)[field].result, "missing_field"
            )

    def test_wind_contract_boundaries_and_non_numeric_values(self):
        row = {
            "station": 1474,
            "time": "2026-11-14T10:00:00",
            "f": 2,
            "fg": 3,
            "d": 360,
        }
        for key, field in (("f", "wind_speed"), ("fg", "wind_gust")):
            for value in (0, 0.01, 1000):
                self.assertEqual(
                    parse_observations([dict(row, **{key: value})], 1474)[field].value,
                    value,
                )
            for value in (True, "2", float("nan"), float("inf"), 10**1000):
                self.assertEqual(
                    parse_observations([dict(row, **{key: value})], 1474)[field].result,
                    "invalid_value",
                )
            rejected = parse_observations([dict(row, **{key: -1})], 1474)[field]
            self.assertEqual(rejected.result, "quality_rejected")
            self.assertEqual(rejected.raw_value, -1)
        for direction in (0.01, 90, 360):
            self.assertEqual(
                parse_observations([dict(row, d=direction)], 1474)[
                    "wind_direction"
                ].value,
                direction,
            )
        for direction in (0, -1, 361, True, "90", float("nan"), 10**1000):
            self.assertEqual(
                parse_observations([dict(row, d=direction)], 1474)[
                    "wind_direction"
                ].result,
                "quality_rejected",
            )
        for text in ("Calm", "VRB", "", "North", [], {}):
            self.assertEqual(
                parse_observations([dict(row, d_txt=text)], 1474)[
                    "wind_direction"
                ].result,
                "quality_rejected",
            )
        for text in ("N", "SSW", None):
            self.assertEqual(
                parse_observations([dict(row, d_txt=text)], 1474)[
                    "wind_direction"
                ].value,
                360,
            )
        for speed in (None, 0, -1, True, "2"):
            self.assertEqual(
                parse_observations([dict(row, f=speed)], 1474)["wind_direction"].result,
                "quality_rejected",
            )
        for value in (None,):
            self.assertEqual(
                parse_observations([dict(row, d=value)], 1474)["wind_direction"].result,
                "null",
            )
        del row["d"]
        self.assertEqual(
            parse_observations([row], 1474)["wind_direction"].result, "missing_field"
        )

    def test_moisture_boundaries_and_types(self):
        row = {"station": 1474, "time": "2026-11-14T10:00:00", "t": -2}
        for value in (0, 100):
            self.assertEqual(
                parse_observations([dict(row, rh=value)], 1474)["humidity"].value,
                value,
            )
        for value in (-1, 101, 109):
            result = parse_observations([dict(row, rh=value)], 1474)["humidity"]
            self.assertEqual(result.result, "quality_rejected")
            self.assertEqual(result.raw_value, value)
            self.assertIsNone(result.value)
        for key, field in (("rh", "humidity"), ("td", "dew_point")):
            for value in (True, "50", "", float("inf"), float("nan"), 10**1000):
                result = parse_observations([dict(row, **{key: value})], 1474)[field]
                self.assertEqual(result.result, "invalid_value")
            self.assertEqual(
                parse_observations([row], 1474)[field].result, "missing_field"
            )
            self.assertEqual(
                parse_observations([dict(row, **{key: None})], 1474)[field].result,
                "null",
            )
        self.assertEqual(
            parse_observations([dict(row, td=-273.16)], 1474)["dew_point"].result,
            "invalid_value",
        )
        self.assertEqual(
            parse_observations([dict(row, td=-8)], 1474)["dew_point"].value, -8
        )

    def test_skew_boundary_preserves_time_without_extra_lifetime(self):
        for ahead in (1, 2, 60, 120):
            state = TemperatureState()
            stamp = datetime.fromtimestamp(1000 + ahead, UTC)
            state.accept(Reading(stamp, 5, "value"), 1000, 50)
            self.assertEqual(state.sample.time, stamp)
            self.assertEqual(state.sample.expires_at, 2800)
            self.assertEqual(state.sample.timestamp_ahead_seconds, ahead)
            state.accept(Reading(stamp, 6, "value"), 1500, 550)
            self.assertEqual(state.sample.expires_at, 2800)
            self.assertEqual(state.status(2800, 1850), "stale")
        for ahead in (120.001, 600, 2400):
            state = TemperatureState()
            state.accept(
                Reading(datetime.fromtimestamp(1000 + ahead, UTC), 5, "value"), 1000, 50
            )
            self.assertEqual(state.status(1000, 50), "error")
            self.assertEqual(state.latest_result, "future_time")

    def test_clock_jumps_cannot_rejuvenate_measurement(self):
        state = TemperatureState()
        reading = Reading(datetime.fromtimestamp(1000, UTC), 5, "value")
        state.accept(reading, 1000, 50)
        self.assertEqual(state.status(900, 1850), "stale")
        state.accept(reading, 1000, 1900)
        self.assertEqual(state.status(1000, 1900), "stale")
        state = TemperatureState()
        state.accept(reading, 1000, 50)
        self.assertEqual(state.status(3000, 51), "stale")
        self.assertEqual(state.status(1000, 52), "stale")

    def test_clock_correction_and_null_revision_cannot_revive_expired_sample(self):
        state = TemperatureState()
        stamp = datetime.fromtimestamp(1000, UTC)
        state.accept(Reading(stamp, 5, "value"), 1000, 50)
        self.assertEqual(state.status(3000, 51), "stale")
        state.accept(Reading(stamp, None, "null"), 1000, 52)
        state.accept(Reading(stamp, 4.9, "value"), 1000, 53)
        self.assertEqual(state.status(1000, 53), "stale")

    def test_null_revision_observes_age_even_without_an_intervening_view(self):
        state = TemperatureState()
        stamp = datetime.fromtimestamp(1000, UTC)
        state.accept(Reading(stamp, 5, "value"), 1000, 50)
        state.accept(Reading(stamp, None, "null"), 3000, 51)
        state.accept(Reading(stamp, 4.9, "value"), 1000, 52)
        self.assertEqual(state.status(1000, 52), "stale")

    def test_withdrawn_sample_can_expire_but_newer_reading_can_recover(self):
        state = TemperatureState()
        stamp = datetime.fromtimestamp(1000, UTC)
        state.accept(Reading(stamp, 5, "value"), 1000, 50)
        state.accept(Reading(stamp, None, "null"), 1001, 51)
        self.assertEqual(state.status(3000, 52), "missing")
        state.accept(Reading(stamp, 4.9, "value"), 1002, 53)
        self.assertEqual(state.status(1002, 53), "stale")
        newer = datetime.fromtimestamp(1600, UTC)
        state.accept(Reading(newer, 5.1, "value"), 1600, 54)
        self.assertEqual(state.status(1600, 54), "current")

    def test_withdrawal_preserves_retained_age_after_clock_correction(self):
        state = TemperatureState()
        stamp = datetime.fromtimestamp(1000, UTC)
        state.accept(Reading(stamp, 5, "value"), 1000, 50)
        state.accept(Reading(stamp, None, "null"), 2200, 51)
        state.accept(Reading(stamp, 4.9, "value"), 1000, 52)
        self.assertEqual(state.status(1000, 52), "retained")

    def test_parser_values_identity_and_full_timestamp(self):
        row = {"station": 1474, "time": "2026-11-13T12:00:00", "t": 0}
        self.assertEqual(parse_temperature([row], 1474).value, 0)
        self.assertEqual(parse_temperature([row], 1474).time.tzinfo, UTC)
        for value in (None, "", "5", True, float("inf"), -9999):
            reading = parse_temperature([dict(row, t=value)], 1474)
            self.assertEqual(
                reading.result, "null" if value is None else "invalid_value"
            )
        for stamp in (None, "2026-11-13", "bad"):
            self.assertEqual(
                parse_temperature([dict(row, time=stamp)], 1474).result, "invalid_time"
            )
        for payload in ([row, row], [{"station": True}], {"status": 500}):
            with self.assertRaises(InvalidResponse):
                parse_temperature(payload, 1474)

    def test_retry_after(self):
        self.assertEqual(retry_seconds("1200", 0), 1200)
        self.assertEqual(retry_seconds("Thu, 01 Jan 1970 00:20:00 GMT", 0), 1200)
        for value in (None, "bad", "-10", "9" * 400):
            self.assertEqual(retry_seconds(value, 0), 0)


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class HARuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        Path(self.temp.name, "custom_components").symlink_to(
            ROOT / "custom_components", target_is_directory=True
        )
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.hass.config.time_zone = "Atlantic/Reykjavik"
        self.requests = []
        self.metadata_requests = 0
        self.station_rows = {1474: STATION}
        self.station_responses = {}
        self.station_http_statuses = {}
        self.metadata_status = 200
        self.response = [
            {
                "station": 1474,
                "time": datetime.now(UTC).isoformat(),
                "t": 5.125,
                "rh": 80,
                "td": 1,
                "f": 2,
                "fg": 3,
                "d": 360,
                "d_txt": "N",
                "p": 1005.25,
                "ps": 1000.4,
            }
        ]
        self.http_status = 200
        self.headers = {}
        self.raw_body = None
        self.block = None
        app = web.Application()
        app.router.add_get("/stations/{station_id}", self.metadata)
        app.router.add_get("/observations/aws/10min/latest", self.observation)
        app.router.add_get("/unexpected", self.redirect_target)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.patch_url = patch(
            "custom_components.vedur_is.api.BASE_URL", f"http://127.0.0.1:{port}"
        )
        self.patch_url.start()
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Isolated test", "country": "IS"}}, self.hass
        )
        # No multicast interface in --network=none. Keep real HTTP, bypass only
        # HA's mDNS-aware resolver/session factory for the loopback fixture server.
        self.session = ClientSession()
        self.session_patches = [
            patch(path, return_value=self.session)
            for path in (
                "custom_components.vedur_is.async_get_clientsession",
                "custom_components.vedur_is.config_flow.async_get_clientsession",
            )
        ]
        for item in self.session_patches:
            item.start()

    async def asyncTearDown(self):
        if self.block:
            self.block.set()
        await self.hass.async_stop(force=True)
        await self.runner.cleanup()
        for item in self.session_patches:
            item.stop()
        await self.session.close()
        self.patch_url.stop()
        self.temp.cleanup()

    async def metadata(self, request):
        self.metadata_requests += 1
        return web.json_response(
            self.station_rows[int(request.match_info["station_id"])],
            status=self.metadata_status,
            headers=self.headers,
        )

    async def observation(self, request):
        self.requests.append(dict(request.query))
        if self.block:
            await self.block.wait()
        if self.raw_body is not None:
            return web.Response(body=self.raw_body)
        station = int(request.query["station_id"])
        return web.json_response(
            self.response
            if station == 1474
            else self.station_responses.get(station, []),
            status=self.station_http_statuses.get(station, self.http_status),
            headers=self.headers,
        )

    async def redirect_target(self, request):
        self.requests.append("redirect_target")
        return web.json_response([{**self.response[0], "t": 99}])

    async def setup_pilot(self):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertEqual(flow["type"], "menu")
        await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "feeds"}
        )
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "temperature"}
        )
        self.assertEqual(flow["type"], "form")
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {}
        )
        self.assertEqual(result["type"], "create_entry")
        self.entry = result["result"]
        await self.hass.async_block_till_done()
        self.coordinator = self.entry.runtime_data
        self.coordinator.jitter = lambda: 0
        self.ids = {
            entity.unique_id.rsplit("official_aws_10min_", 1)[1]: entity.entity_id
            for entity in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }
        self.assertEqual(
            set(self.ids),
            {
                "temperature",
                "observation_time",
                "data_status",
                "humidity",
                "humidity_observation_time",
                "humidity_data_status",
                "dew_point",
                "dew_point_observation_time",
                "dew_point_data_status",
                "wind_speed",
                "wind_speed_observation_time",
                "wind_speed_data_status",
                "wind_gust",
                "wind_gust_observation_time",
                "wind_gust_data_status",
                "wind_direction",
                "wind_direction_observation_time",
                "wind_direction_data_status",
                "sea_level_pressure",
                "sea_level_pressure_observation_time",
                "sea_level_pressure_data_status",
                "station_pressure",
                "station_pressure_observation_time",
                "station_pressure_data_status",
            },
        )

    def sensor(self, kind="temperature"):
        return self.hass.states.get(self.ids[kind])

    async def fetch(self):
        self.coordinator.gate.next_allowed = 0
        await self.coordinator.async_refresh()
        await self.hass.async_block_till_done()

    async def test_shared_observations_survive_entry_reload_without_rejuvenation(self):
        from custom_components.vedur_is import station_runtime
        from custom_components.vedur_is.location import OBSERVATIONS

        await self.setup_pilot()
        lease = await station_runtime(self.hass).acquire(OBSERVATIONS, 1474)
        original = self.coordinator
        sample = original.state.sample
        ids = dict(self.ids)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertIs(self.entry.runtime_data, original)
        self.assertIs(original.state.sample, sample)
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(
            {
                entity.unique_id.rsplit("official_aws_10min_", 1)[1]: entity.entity_id
                for entity in er.async_entries_for_config_entry(
                    er.async_get(self.hass), self.entry.entry_id
                )
            },
            ids,
        )
        original.now = lambda: sample.expires_at + 1
        original._publish()
        self.assertEqual(self.sensor().state, "unavailable")
        self.assertEqual(self.sensor("data_status").state, "stale")
        self.assertEqual(len(self.requests), 1)
        await lease.release()
        self.assertFalse(original._stopped, "Fixed entry still owns observations")

    async def test_entry_unload_does_not_cancel_other_observation_consumers_request(
        self,
    ):
        from custom_components.vedur_is import station_runtime
        from custom_components.vedur_is.location import OBSERVATIONS

        await self.setup_pilot()
        lease = await station_runtime(self.hass).acquire(OBSERVATIONS, 1474)
        self.block = asyncio.Event()
        self.coordinator.gate.next_allowed = 0
        refresh = asyncio.create_task(self.coordinator.async_refresh())
        for _ in range(100):
            if len(self.requests) == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(len(self.requests), 2)
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        self.assertFalse(self.coordinator._stopped)
        self.assertFalse(self.coordinator.listeners)
        self.assertFalse(refresh.done())
        self.block.set()
        await refresh
        self.assertEqual(lease.coordinator.state.sample.value, 5.125)
        await lease.release()
        self.assertTrue(self.coordinator._stopped)
        self.assertTrue(self.coordinator._poll.cancelled())

    async def test_raw_http_to_three_sensors_units_and_identity(self):
        await self.setup_pilot()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(self.sensor().attributes["device_class"], "temperature")
        self.assertEqual(self.sensor().attributes["unit_of_measurement"], "°C")
        self.assertNotIn("state_class", self.sensor().attributes)
        self.assertEqual(self.sensor("data_status").state, "current")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(
            self.requests[0], {"station_id": "1474", "parameters": "basic"}
        )
        reg = er.async_get(self.hass)
        reg.async_update_entity_options(
            self.ids["temperature"], "sensor", {"unit_of_measurement": "°F"}
        )
        await self.hass.async_block_till_done()
        self.assertEqual(self.sensor().attributes["unit_of_measurement"], "°F")
        self.assertAlmostEqual(float(self.sensor().state), 41.225)
        before = dict(self.ids)
        observed = self.sensor("observation_time").state
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(
            len(self.requests), 1, "Reload must respect the previous request gate"
        )
        self.assertAlmostEqual(float(self.sensor().state), 41.225)
        self.assertEqual(self.sensor("observation_time").state, observed)
        self.coordinator = self.entry.runtime_data
        await self.fetch()
        registered = {
            entity.unique_id.rsplit("official_aws_10min_", 1)[1]: entity.entity_id
            for entity in er.async_entries_for_config_entry(reg, self.entry.entry_id)
        }
        self.assertEqual(registered, before)
        self.assertEqual(self.sensor().attributes["unit_of_measurement"], "°F")

    async def test_failure_retains_then_expires_without_poll_and_recovers(self):
        await self.setup_pilot()
        original_time = self.sensor("observation_time").state
        self.http_status = 503
        self.headers = {"Retry-After": "3600"}
        await self.fetch()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(self.sensor("data_status").state, "retained")
        self.assertFalse(
            self.coordinator.gate.next_allowed < self.hass.loop.time() + 3590
        )
        self.coordinator.state.sample.expiry_deadline = self.hass.loop.time() + 0.02
        self.coordinator._publish()
        await asyncio.sleep(0.05)
        self.assertEqual(self.sensor().state, "unavailable")
        self.assertEqual(self.sensor("data_status").state, "stale")
        self.assertEqual(self.sensor("observation_time").state, original_time)
        await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), 2)
        self.http_status = 200
        self.response[0] = {
            "station": 1474,
            "time": datetime.now(UTC).isoformat(),
            "t": 0,
        }
        await self.fetch()
        self.assertEqual(self.sensor().state, "0")
        self.assertEqual(self.sensor("data_status").state, "current")

    async def test_unexpected_redirect_does_not_replace_observation(self):
        await self.setup_pilot()
        original_expiry = self.sensor().attributes["expires_at"]
        self.http_status = 302
        self.headers = {"Location": "/unexpected", "Retry-After": "1800"}
        await self.fetch()
        self.assertEqual(len(self.requests), 2)
        diagnostic = self.sensor("data_status")
        self.assertEqual(diagnostic.state, "retained")
        self.assertEqual(diagnostic.attributes["latest_result"], "http_302")
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(self.sensor().attributes["expires_at"], original_expiry)
        self.assertGreaterEqual(
            self.coordinator.gate.next_allowed - self.hass.loop.time(), 1799
        )

    async def test_startup_error_missing_and_same_time_revision(self):
        self.response = {"status": 500, "detail": "Synthetic provider failure"}
        await self.setup_pilot()
        self.assertEqual(self.sensor().state, "unavailable")
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "provider_error"
        )
        stamp = datetime.now(UTC).isoformat()
        self.response = [{"station": 1474, "time": stamp, "t": None}]
        await self.fetch()
        self.assertEqual(self.sensor().state, "unknown")
        self.response[0]["t"] = -1.25
        await self.fetch()
        expiry = self.sensor().attributes["expires_at"]
        self.assertEqual(self.sensor().state, "-1.25")
        self.response[0]["t"] = -1.5
        await self.fetch()
        self.assertEqual(self.sensor().state, "-1.5")
        self.assertEqual(self.sensor().attributes["expires_at"], expiry)
        self.response[0]["t"] = None
        await self.fetch()
        self.assertEqual(self.sensor().state, "unknown")
        self.assertEqual(self.sensor("observation_time").state, "unknown")

    async def test_captured_late_field_through_http_and_ha(self):
        from tests.test_audit import CASES, raw

        self.response = []
        # Captured values/time; station remapped only to route the fixed pilot.
        now = [CASES["partial_ten_minute"]["finished"]]
        await self.setup_pilot()
        self.coordinator.now = lambda: now[0]
        self.response = [dict(raw("partial_ten_minute"), station=1474)]
        await self.fetch()
        self.assertEqual(self.sensor().state, "unknown")
        self.response = [dict(raw("completed_ten_minute"), station=1474)]
        now[0] = CASES["completed_ten_minute"]["finished"]
        await self.fetch()
        self.assertEqual(self.sensor().state, "10.1")
        self.assertEqual(self.sensor("data_status").state, "current")

    async def test_expired_captured_row_cannot_revive_after_clock_rollback_and_reload(
        self,
    ):
        fixture = json.loads(
            (ROOT / "tests/fixtures/basic-observations.json").read_text()
        )
        row = next(
            case["row"]
            for case in fixture["examples"]
            if case["row"]["station"] == 1474
        )
        stamp = datetime.fromisoformat(row["time"]).replace(tzinfo=UTC)
        self.response = []
        await self.setup_pilot()
        self.response = [row]
        wall = stamp.timestamp() + 300
        self.coordinator.now = lambda: wall
        await self.fetch()
        self.assertEqual(float(self.sensor().state), row["t"])
        original_expiry = self.sensor().attributes["expires_at"]

        wall = stamp.timestamp() + 1860
        self.coordinator._publish()
        self.assertEqual(self.sensor("data_status").state, "stale")
        wall = stamp.timestamp() + 660
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(self.sensor().state, "unavailable")
        self.assertEqual(self.sensor("observation_time").state, stamp.isoformat())
        self.coordinator = self.entry.runtime_data
        self.coordinator.now = lambda: wall
        await self.fetch()
        self.assertEqual(self.sensor().state, "unavailable")
        diagnostic = self.sensor("data_status")
        self.assertEqual(diagnostic.state, "stale")
        self.assertEqual(diagnostic.attributes["expires_at"], original_expiry)
        self.assertEqual(self.sensor("observation_time").state, stamp.isoformat())

        # Synthetic next valid period: the lifetime latch must not block recovery.
        self.response = [{**row, "time": (stamp + timedelta(minutes=10)).isoformat()}]
        await self.fetch()
        self.assertEqual(self.sensor("data_status").state, "current")

    async def test_single_flight_expiry_during_hang_and_unload(self):
        await self.setup_pilot()
        self.coordinator.state.sample.expiry_deadline = self.hass.loop.time() + 0.02
        self.coordinator._publish()
        self.block = asyncio.Event()
        self.coordinator.gate.next_allowed = 0
        tasks = [
            asyncio.create_task(self.coordinator.async_refresh()) for _ in range(3)
        ]
        await asyncio.sleep(0.06)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.sensor().state, "unavailable")
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(self.coordinator._stopped)
        self.assertFalse(self.coordinator.listeners)
        self.assertTrue(self.coordinator._poll.cancelled())
        self.assertTrue(self.coordinator._task.cancelled())

    async def test_invalid_json_bounds_and_backoff_reset(self):
        await self.setup_pilot()
        for attempt, delay in enumerate((300, 600, 900, 900), 1):
            self.http_status = 503
            await self.fetch()
            self.assertEqual(self.coordinator.gate.failures, attempt)
            self.assertAlmostEqual(
                self.coordinator.gate.next_allowed - self.hass.loop.time(),
                delay,
                delta=2,
            )
        self.http_status = 200
        self.response = []
        await self.fetch()
        self.assertEqual(self.coordinator.gate.failures, 0)
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "omitted"
        )
        self.response = "x" * 1000
        with patch("custom_components.vedur_is.api.MAX_BODY", 100):
            await self.fetch()
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "response_too_large"
        )
        self.raw_body = b'{"station":'
        await self.fetch()
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "invalid_json"
        )

    async def test_timeout_is_not_missing_or_zero(self):
        await self.setup_pilot()
        self.block = asyncio.Event()
        with patch("custom_components.vedur_is.api.REQUEST_TIMEOUT", 0.02):
            await self.fetch()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(self.sensor("data_status").state, "retained")
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "timeout"
        )

    async def test_restart_with_failed_api_does_not_restore_temperature(self):
        await self.setup_pilot()
        self.assertEqual(self.sensor("humidity").state, "80")
        self.assertEqual(self.sensor("dew_point").state, "1")
        original_ids = dict(self.ids)
        await self.hass.async_start()
        with self.assertNoLogs("homeassistant.core", level="ERROR"):
            await self.hass.async_stop()
        self.assertIsNone(self.coordinator._shutdown_listener)
        self.assertTrue(self.coordinator._stopped)
        self.assertTrue(self.coordinator._poll.cancelled())
        self.http_status = 503
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Restart test", "country": "IS"}}, self.hass
        )
        await self.hass.async_block_till_done()
        entries = self.hass.config_entries.async_entries("vedur_is")
        self.assertEqual(len(entries), 1)
        registry_ids = {
            entity.entity_id
            for entity in er.async_entries_for_config_entry(
                er.async_get(self.hass), entries[0].entry_id
            )
        }
        self.assertEqual(registry_ids, set(original_ids.values()))
        self.assertEqual(self.sensor().state, "unavailable")
        self.assertEqual(self.sensor("observation_time").state, "unknown")
        self.assertEqual(self.sensor("data_status").state, "error")
        for field in (
            "humidity",
            "dew_point",
            "wind_speed",
            "wind_gust",
            "wind_direction",
            "sea_level_pressure",
            "station_pressure",
        ):
            self.assertEqual(self.sensor(field).state, "unavailable")
            self.assertEqual(self.sensor(field + "_observation_time").state, "unknown")
            self.assertEqual(self.sensor(field + "_data_status").state, "error")

    async def test_metadata_failure_honours_retry_without_creating_entry(self):
        self.metadata_status = 503
        self.headers = {"Retry-After": "3600"}
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "feeds"}
        )
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "temperature"}
        )
        for _ in range(2):
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {}
            )
            self.assertEqual(result["errors"], {"base": "cannot_connect"})
        self.assertEqual(self.metadata_requests, 1)
        self.assertEqual(self.hass.config_entries.async_entries("vedur_is"), [])

    async def test_newer_missing_out_of_order_future_and_small_skew(self):
        await self.setup_pilot()
        now = datetime.now(UTC).timestamp()
        original = self.sensor("observation_time").state
        self.response = [
            {
                "station": 1474,
                "time": datetime.fromtimestamp(now + 1, UTC).isoformat(),
                "t": None,
            }
        ]
        await self.fetch()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(self.sensor("observation_time").state, original)
        self.assertEqual(self.sensor("data_status").state, "retained")
        self.response = [
            {
                "station": 1474,
                "time": datetime.fromtimestamp(now - 600, UTC).isoformat(),
                "t": 99,
            }
        ]
        await self.fetch()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "out_of_order"
        )
        self.response[0]["time"] = datetime.fromtimestamp(now + 1800, UTC).isoformat()
        await self.fetch()
        self.assertEqual(self.sensor().state, "5.125")
        self.assertEqual(
            self.sensor("data_status").attributes["latest_result"], "future_time"
        )
        self.response[0] = {
            "station": 1474,
            "time": datetime.fromtimestamp(now + 60, UTC).isoformat(),
            "t": 7,
        }
        await self.fetch()
        self.assertEqual(self.sensor().state, "7")
        self.assertGreater(self.sensor().attributes["timestamp_ahead_seconds"], 55)

    async def load_moisture_capture(self, name):
        evidence = json.loads(
            (ROOT / "tests/fixtures/moisture-evidence.json").read_text()
        )
        cases = evidence["examples"][name]
        self.response = []
        await self.setup_pilot()
        self.test_now = datetime.fromisoformat(cases[0]["received_utc"]).timestamp()
        self.coordinator.now = lambda: self.test_now
        return cases

    async def test_captured_moisture_values_units_and_shared_poll(self):
        (case,) = await self.load_moisture_capture("pilot_row")
        self.response = [case["row"]]
        await self.fetch()
        for field, value, unit, device_class in (
            ("humidity", 95, "%", "humidity"),
            ("dew_point", 8.14, "°C", "temperature"),
        ):
            sensor = self.sensor(field)
            self.assertEqual(float(sensor.state), value)
            self.assertEqual(sensor.attributes["unit_of_measurement"], unit)
            self.assertEqual(sensor.attributes["device_class"], device_class)
            self.assertNotIn("state_class", sensor.attributes)
            self.assertEqual(self.sensor(field + "_data_status").state, "current")
            self.assertEqual(
                sensor.attributes["observation_time"], "2026-11-01T22:50:00+00:00"
            )
        requests = len(self.requests)
        await self.hass.services.async_call(
            "homeassistant",
            "update_entity",
            {"entity_id": list(self.ids.values())},
            blocking=True,
        )
        self.assertEqual(
            len(self.requests),
            requests,
            "All observation entities share one request gate",
        )
        registry = er.async_get(self.hass)
        registry.async_update_entity_options(
            self.ids["dew_point"], "sensor", {"unit_of_measurement": "°F"}
        )
        await self.hass.async_block_till_done()
        self.assertAlmostEqual(float(self.sensor("dew_point").state), 46.652)
        self.assertEqual(self.sensor("humidity").attributes["unit_of_measurement"], "%")
        self.assertEqual(self.sensor().attributes["unit_of_measurement"], "°C")

    async def test_captured_late_moisture_arrives_at_unchanged_timestamp(self):
        cases = await self.load_moisture_capture("rh:null_to_numeric")
        for index, case in enumerate(cases):
            # Exact captured fields/time, station 3470 remapped to route the pilot.
            self.response = [dict(case["row"], station=1474)]
            self.test_now = datetime.fromisoformat(case["received_utc"]).timestamp()
            await self.fetch()
            for field, expected in (("humidity", "72"), ("dew_point", "5.28")):
                self.assertEqual(
                    self.sensor(field).state, expected if index else "unknown"
                )
        self.assertEqual(
            self.sensor("humidity").attributes["observation_time"],
            self.sensor("dew_point").attributes["observation_time"],
        )

    async def test_partial_moisture_keeps_own_time_and_expires_independently(self):
        (case,) = await self.load_moisture_capture("pilot_row")
        self.response = [case["row"]]
        await self.fetch()
        original = self.sensor("humidity").attributes["observation_time"]
        self.test_now += 600
        self.response = [
            dict(
                case["row"],
                time=datetime.fromtimestamp(self.test_now, UTC).isoformat(),
                t=10,
                rh=None,
                td=7,
            )
        ]
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "95")
        self.assertEqual(
            self.sensor("humidity").attributes["observation_time"], original
        )
        self.assertEqual(self.sensor("humidity_data_status").state, "retained")
        self.assertEqual(self.sensor("dew_point_data_status").state, "current")
        self.coordinator.states["humidity"].sample.expiry_deadline = (
            self.hass.loop.time() + 0.02
        )
        self.coordinator._publish()
        count = len(self.requests)
        await asyncio.sleep(0.06)
        self.assertEqual(self.sensor("humidity").state, "unavailable")
        self.assertEqual(self.sensor("humidity_data_status").state, "stale")
        self.assertEqual(self.sensor("dew_point").state, "7")
        self.assertEqual(self.sensor().state, "10")
        self.assertEqual(len(self.requests), count)

    async def test_humidity_quality_rejection_never_clamps_or_hides_behind_cache(self):
        (case,) = await self.load_moisture_capture("kauptun_quality_flag")
        # Station 31475 remapped; values and time unchanged for the rejection step.
        row = dict(case["row"], station=1474)
        self.response = [dict(row, rh=99)]  # synthetic preceding nominal revision
        await self.fetch()
        self.response = [row]
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "unknown")
        status = self.sensor("humidity_data_status")
        self.assertEqual(status.state, "quality_rejected")
        self.assertEqual(status.attributes["rejected_value"], 101)
        self.assertEqual(
            status.attributes["quality_flags"], ["humidity_outside_nominal_range"]
        )
        self.assertEqual(
            status.attributes["rejected_time"], "2026-11-05T22:20:00+00:00"
        )
        self.assertEqual(self.sensor().state, "6.88")
        self.assertEqual(self.sensor("dew_point").state, "unknown")
        self.http_status = 503
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "unknown")
        self.assertEqual(
            self.sensor("humidity_data_status").attributes["latest_result"], "http_503"
        )
        self.http_status = 200
        self.response = [dict(row, rh=100)]
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "100")
        self.assertIsNone(
            self.sensor("humidity_data_status").attributes["rejected_value"]
        )

    async def test_dew_point_flag_uses_same_row_not_cached_temperature(self):
        self.response[0].update(t=5, rh=80, td=6)
        await self.setup_pilot()
        flag = ["dew_point_above_temperature"]
        self.assertEqual(self.sensor("dew_point").state, "6")
        self.assertEqual(self.sensor("dew_point").attributes["quality_flags"], flag)
        self.response[0].update(t=None, td=7)
        await self.fetch()
        self.assertEqual(self.sensor("dew_point").state, "7")
        self.assertEqual(self.sensor("dew_point").attributes["quality_flags"], [])
        self.response[0].update(t=5, td=6)
        await self.fetch()
        self.response[0] = {
            "station": 1474,
            "time": datetime.now(UTC).isoformat(),
            "t": 9,
            "rh": 80,
        }
        await self.fetch()
        self.assertEqual(self.sensor("dew_point").state, "6")
        self.assertEqual(self.sensor("dew_point").attributes["quality_flags"], flag)

    async def test_moisture_revisions_withdrawal_and_old_or_future_rows(self):
        self.response[0].update(rh=80, td=-2)
        await self.setup_pilot()
        row = dict(self.response[0])
        expiry = self.sensor("humidity").attributes["expires_at"]
        for rh, td, expected in (
            (81, -3, "81"),
            (None, None, "unknown"),
            (82, -4, "82"),
        ):
            self.response = [dict(row, rh=rh, td=td)]
            await self.fetch()
            self.assertEqual(self.sensor("humidity").state, expected)
        self.assertEqual(self.sensor("humidity").attributes["expires_at"], expiry)
        now = datetime.fromisoformat(row["time"]).timestamp()
        for offset, reason in ((-600, "out_of_order"), (1800, "future_time")):
            self.response = [
                dict(
                    row,
                    time=datetime.fromtimestamp(now + offset, UTC).isoformat(),
                    rh=1,
                    td=1,
                )
            ]
            await self.fetch()
            for field, expected in (("humidity", "82"), ("dew_point", "-4")):
                self.assertEqual(self.sensor(field).state, expected)
                self.assertEqual(
                    self.sensor(field + "_data_status").attributes["latest_result"],
                    reason,
                )
        self.response = [
            dict(
                row, time=datetime.fromtimestamp(now + 60, UTC).isoformat(), rh=0, td=0
            )
        ]
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "0")
        self.assertEqual(self.sensor("dew_point").state, "0")

    async def test_moisture_failure_expires_while_request_hangs(self):
        self.response[0].update(rh=80, td=-2)
        await self.setup_pilot()
        self.http_status = 503
        await self.fetch()
        for field in ("humidity", "dew_point"):
            self.assertEqual(self.sensor(field + "_data_status").state, "retained")
            self.coordinator.states[field].sample.expiry_deadline = (
                self.hass.loop.time() + 0.02
            )
        self.coordinator._publish()
        self.block = asyncio.Event()
        task = asyncio.create_task(self.fetch())
        await asyncio.sleep(0.06)
        for field in ("humidity", "dew_point"):
            self.assertEqual(self.sensor(field).state, "unavailable")
            self.assertEqual(self.sensor(field + "_data_status").state, "stale")
        self.block.set()
        await task

    async def test_invalid_moisture_is_isolated_from_other_fields(self):
        await self.setup_pilot()
        self.response[0].update(rh="80", td=-3, t=4)
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "80")
        self.assertEqual(self.sensor("humidity_data_status").state, "retained")
        self.assertEqual(
            self.sensor("humidity_data_status").attributes["latest_result"],
            "invalid_value",
        )
        self.assertEqual(self.sensor("dew_point").state, "-3")
        self.assertEqual(self.sensor().state, "4")
        self.response[0].update(rh=70, td=True)
        await self.fetch()
        self.assertEqual(self.sensor("humidity").state, "70")
        self.assertEqual(self.sensor("humidity_data_status").state, "current")
        self.assertEqual(self.sensor("dew_point").state, "-3")
        self.assertEqual(self.sensor("dew_point_data_status").state, "retained")

    async def test_moisture_reload_preserves_ids_units_and_sample_times(self):
        await self.setup_pilot()
        registry = er.async_get(self.hass)
        registry.async_update_entity_options(
            self.ids["dew_point"], "sensor", {"unit_of_measurement": "°F"}
        )
        await self.hass.async_block_till_done()
        before = {
            item.unique_id: item.entity_id
            for item in er.async_entries_for_config_entry(registry, self.entry.entry_id)
        }
        times = {
            field: self.sensor(field).attributes["observation_time"]
            for field in ("humidity", "dew_point")
        }
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        for field, observed in times.items():
            self.assertEqual(
                self.sensor(field).attributes["observation_time"], observed
            )
        self.coordinator = self.entry.runtime_data
        await self.fetch()
        after = {
            item.unique_id: item.entity_id
            for item in er.async_entries_for_config_entry(registry, self.entry.entry_id)
        }
        self.assertEqual(before, after)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(
            self.sensor("dew_point").attributes["unit_of_measurement"], "°F"
        )
        self.assertAlmostEqual(float(self.sensor("dew_point").state), 33.8)
        self.assertEqual(self.sensor("humidity").state, "80")

    async def load_wind_capture(self, name):
        evidence = json.loads((ROOT / "tests/fixtures/wind-evidence.json").read_text())
        cases = evidence["examples"][name]
        self.response = []
        await self.setup_pilot()
        self.test_now = datetime.fromisoformat(cases[0]["received_utc"]).timestamp()
        self.coordinator.now = lambda: self.test_now
        return cases

    async def test_captured_wind_http_units_periods_and_shared_request(self):
        (case,) = await self.load_wind_capture("pilot_row")
        self.response = [case["row"]]
        await self.fetch()
        for field, key, unit, device_class, period in (
            ("wind_speed", "f", "m/s", "wind_speed", 600),
            ("wind_gust", "fg", "m/s", "wind_speed", 3),
            ("wind_direction", "d", "°", "wind_direction", 600),
        ):
            sensor = self.sensor(field)
            self.assertEqual(float(sensor.state), case["row"][key])
            self.assertEqual(sensor.attributes["unit_of_measurement"], unit)
            self.assertEqual(sensor.attributes["device_class"], device_class)
            self.assertEqual(sensor.attributes["averaging_period_seconds"], period)
            self.assertNotIn("state_class", sensor.attributes)
            self.assertEqual(self.sensor(field + "_data_status").state, "current")
            self.assertEqual(
                sensor.attributes["observation_time"], case["row"]["time"] + "+00:00"
            )
        self.assertEqual(
            self.sensor("wind_gust").attributes["maximum_period_seconds"], 600
        )
        count = len(self.requests)
        await self.hass.services.async_call(
            "homeassistant",
            "update_entity",
            {"entity_id": list(self.ids.values())},
            blocking=True,
        )
        self.assertEqual(len(self.requests), count)

    async def test_captured_calm_conflict_clears_old_bearing_not_speed(self):
        (case,) = await self.load_wind_capture("pilot:zero_direction_positive_mean")
        # Synthetic usable predecessor, followed by the exact captured conflict.
        row = case["row"]
        stamp = datetime.fromisoformat(row["time"]).replace(tzinfo=UTC).timestamp()
        self.response = [
            dict(
                row,
                time=datetime.fromtimestamp(stamp - 600, UTC).isoformat(),
                d=90,
                d_txt="E",
            )
        ]
        await self.fetch()
        self.assertEqual(self.sensor("wind_direction").state, "90")
        self.response = [row]
        await self.fetch()
        self.assertEqual(self.sensor("wind_direction").state, "unknown")
        status = self.sensor("wind_direction_data_status")
        self.assertEqual(status.state, "quality_rejected")
        self.assertEqual(status.attributes["raw_direction"], 0)
        self.assertEqual(status.attributes["raw_direction_text"], "Calm")
        self.assertEqual(status.attributes["same_row_wind_speed_m_s"], 1.4)
        self.assertEqual(status.attributes["rejected_time"], row["time"] + "+00:00")
        self.assertEqual(float(self.sensor("wind_speed").state), 1.4)
        self.assertEqual(float(self.sensor("wind_gust").state), 2.4)
        # A same-timestamp correction recovers without creating a fresh deadline.
        expiry = self.sensor("wind_speed").attributes["expires_at"]
        self.response = [dict(row, d=360, d_txt="N")]
        await self.fetch()
        self.assertEqual(self.sensor("wind_direction").state, "360")
        self.assertEqual(self.sensor("wind_direction").attributes["expires_at"], expiry)

    async def test_captured_zero_mean_and_positive_gust(self):
        (case,) = await self.load_wind_capture("pilot:nonzero_direction_with_zero_mean")
        self.response = [case["row"]]
        await self.fetch()
        self.assertEqual(float(self.sensor("wind_speed").state), 0)
        self.assertEqual(float(self.sensor("wind_gust").state), case["row"]["fg"])
        self.assertEqual(self.sensor("wind_direction").state, "unknown")
        self.assertIn(
            "direction_with_zero_mean",
            self.sensor("wind_direction_data_status").attributes["quality_flags"],
        )

    async def test_captured_wind_fields_arrive_late_at_same_timestamp(self):
        cases = await self.load_wind_capture("f:null_to_numeric")
        for index, case in enumerate(cases):
            # Original station 3470 values/time, remapped only to route fixed pilot.
            self.response = [dict(case["row"], station=1474)]
            self.test_now = datetime.fromisoformat(case["received_utc"]).timestamp()
            await self.fetch()
            for field, value in (
                ("wind_speed", 3.23),
                ("wind_gust", 6.5),
                ("wind_direction", 126),
            ):
                if index:
                    self.assertEqual(float(self.sensor(field).state), value)
                else:
                    self.assertEqual(self.sensor(field).state, "unknown")

    async def test_captured_zero_wind_withdrawal_preserves_other_fields(self):
        evidence = json.loads(
            (ROOT / "tests/fixtures/observation-coverage.json").read_text()
        )
        cases = evidence["wind_speed:value_to_null"]
        self.response = []
        await self.setup_pilot()
        self.coordinator.now = lambda: self.test_now
        for index, case in enumerate(cases):
            # Original 6975 values and receipt/source times. Remap only the ID
            # to exercise the fixed-pilot HTTP/HA harness, not admit the station.
            self.response = [dict(case["row"], station=1474)]
            self.test_now = datetime.fromisoformat(case["received_utc"]).timestamp()
            await self.fetch()
            for field in ("wind_speed", "wind_gust"):
                self.assertEqual(
                    self.sensor(field).state, "unknown" if index else "0.0"
                )
                self.assertEqual(
                    self.sensor(field + "_data_status").state,
                    "missing" if index else "current",
                )
            self.assertEqual(float(self.sensor().state), -7.75)
            self.assertEqual(float(self.sensor("station_pressure").state), 913.12)
            self.assertEqual(self.sensor("humidity").state, "unknown")
            self.assertEqual(
                self.sensor("humidity_data_status").state, "quality_rejected"
            )
            if index:
                self.assertEqual(
                    float(self.sensor("sea_level_pressure").state), 1014.13
                )
            else:
                self.assertEqual(self.sensor("sea_level_pressure").state, "unknown")

    async def test_captured_numeric_bearing_revision_keeps_original_expiry(self):
        evidence = json.loads(
            (ROOT / "tests/fixtures/observation-coverage.json").read_text()
        )
        cases = evidence["wind_direction:value_revision"]
        self.response = []
        await self.setup_pilot()
        self.coordinator.now = lambda: self.test_now
        expiry = None
        for case, expected in zip(cases, (42, 43), strict=True):
            # Original 6430 values/times; only route through pilot station 1474.
            self.response = [dict(case["row"], station=1474)]
            self.test_now = datetime.fromisoformat(case["received_utc"]).timestamp()
            await self.fetch()
            sensor = self.sensor("wind_direction")
            self.assertEqual(float(sensor.state), expected)
            self.assertEqual(
                sensor.attributes["observation_time"], "2026-11-12T16:00:00+00:00"
            )
            if expiry is not None:
                self.assertEqual(sensor.attributes["expires_at"], expiry)
            expiry = sensor.attributes["expires_at"]
        self.test_now = datetime(2026, 11, 12, 16, 30, tzinfo=UTC).timestamp()
        self.coordinator._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.sensor("wind_direction").state, "unavailable")

    async def test_wind_missing_mean_does_not_remove_gust_or_borrow_cached_speed(self):
        await self.setup_pilot()
        row = self.response[0]
        row.update(time=datetime.now(UTC).isoformat(), f=None, fg=4)
        await self.fetch()
        self.assertEqual(self.sensor("wind_speed").state, "2")
        self.assertEqual(self.sensor("wind_speed_data_status").state, "retained")
        self.assertEqual(self.sensor("wind_gust").state, "4")
        self.assertEqual(self.sensor("wind_direction").state, "unknown")
        self.assertIn(
            "direction_without_valid_mean",
            self.sensor("wind_direction_data_status").attributes["quality_flags"],
        )
        self.coordinator.states["wind_speed"].sample.expiry_deadline = (
            self.hass.loop.time() + 0.02
        )
        self.coordinator._publish()
        count = len(self.requests)
        await asyncio.sleep(0.06)
        self.assertEqual(self.sensor("wind_speed").state, "unavailable")
        self.assertEqual(self.sensor("wind_gust").state, "4")
        self.assertEqual(len(self.requests), count)

    async def test_wind_revisions_and_timestamp_checks_do_not_reset_age(self):
        await self.setup_pilot()
        row = dict(self.response[0])
        expiry = self.sensor("wind_gust").attributes["expires_at"]
        self.response = [dict(row, fg=None, d=None)]
        await self.fetch()
        self.assertEqual(self.sensor("wind_gust").state, "unknown")
        self.assertEqual(self.sensor("wind_direction").state, "unknown")
        self.response = [dict(row, fg=4, d=90, d_txt="E")]
        await self.fetch()
        self.assertEqual(self.sensor("wind_gust").attributes["expires_at"], expiry)
        stamp = datetime.fromisoformat(row["time"]).timestamp()
        for offset, result in ((-600, "out_of_order"), (1800, "future_time")):
            self.response = [
                dict(
                    row,
                    time=datetime.fromtimestamp(stamp + offset, UTC).isoformat(),
                    f=0,
                    fg=0,
                    d=0,
                    d_txt="Calm",
                )
            ]
            await self.fetch()
            for field, expected in (
                ("wind_speed", "2"),
                ("wind_gust", "4"),
                ("wind_direction", "90"),
            ):
                self.assertEqual(self.sensor(field).state, expected)
                self.assertEqual(
                    self.sensor(field + "_data_status").attributes["latest_result"],
                    result,
                )

    async def test_negative_speed_and_gust_below_mean_never_correct_values(self):
        await self.setup_pilot()
        self.response[0].update(f=5, fg=4)
        await self.fetch()
        for field, expected in (("wind_speed", "5"), ("wind_gust", "4")):
            self.assertEqual(self.sensor(field).state, expected)
            self.assertEqual(
                self.sensor(field).attributes["quality_flags"], ["gust_below_mean"]
            )
        self.response[0].update(f=-1, fg=4)
        await self.fetch()
        self.assertEqual(self.sensor("wind_speed").state, "unknown")
        self.assertEqual(
            self.sensor("wind_speed_data_status").attributes["rejected_value"], -1
        )
        self.assertEqual(self.sensor("wind_gust").state, "4")
        self.assertEqual(self.sensor("wind_direction").state, "unknown")

    async def test_wind_failure_expires_without_new_response(self):
        await self.setup_pilot()
        self.http_status = 503
        await self.fetch()
        fields = ("wind_speed", "wind_gust", "wind_direction")
        for field in fields:
            self.assertEqual(self.sensor(field + "_data_status").state, "retained")
            self.coordinator.states[field].sample.expiry_deadline = (
                self.hass.loop.time() + 0.02
            )
        self.coordinator._publish()
        self.block = asyncio.Event()
        task = asyncio.create_task(self.fetch())
        await asyncio.sleep(0.06)
        for field in fields:
            self.assertEqual(self.sensor(field).state, "unavailable")
            self.assertEqual(self.sensor(field + "_data_status").state, "stale")
        self.block.set()
        await task

    async def test_wind_unit_override_survives_reload_and_does_not_change_gust(self):
        await self.setup_pilot()
        registry = er.async_get(self.hass)
        before = {
            e.unique_id: e.entity_id
            for e in er.async_entries_for_config_entry(registry, self.entry.entry_id)
        }
        registry.async_update_entity_options(
            self.ids["wind_speed"], "sensor", {"unit_of_measurement": "km/h"}
        )
        await self.hass.async_block_till_done()
        self.assertAlmostEqual(float(self.sensor("wind_speed").state), 7.2)
        self.assertEqual(
            self.sensor("wind_gust").attributes["unit_of_measurement"], "m/s"
        )
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertAlmostEqual(float(self.sensor("wind_speed").state), 7.2)
        self.coordinator = self.entry.runtime_data
        await self.fetch()
        self.assertEqual(
            before,
            {
                e.unique_id: e.entity_id
                for e in er.async_entries_for_config_entry(
                    registry, self.entry.entry_id
                )
            },
        )
        self.assertAlmostEqual(float(self.sensor("wind_speed").state), 7.2)
        self.assertEqual(self.sensor("wind_direction").state, "360")

    async def load_pressure_capture(self, name):
        evidence = json.loads(
            (ROOT / "tests/fixtures/pressure-evidence.json").read_text()
        )
        cases = evidence["examples"][name]
        self.response = []
        await self.setup_pilot()
        self.test_now = datetime.fromisoformat(cases[0]["received_utc"]).timestamp()
        self.coordinator.now = lambda: self.test_now
        return cases

    async def test_captured_pressure_raw_to_ha_reference_level_class_and_units(self):
        (case,) = await self.load_pressure_capture("pilot_row")
        self.response = [case["row"]]
        await self.fetch()
        for field, value, level, period in (
            ("sea_level_pressure", 1026.1, "sea_level", None),
            ("station_pressure", 1021.3, "station_level", 60),
        ):
            sensor = self.sensor(field)
            self.assertEqual(float(sensor.state), value)
            self.assertEqual(sensor.attributes["device_class"], "atmospheric_pressure")
            self.assertEqual(sensor.attributes["unit_of_measurement"], "hPa")
            self.assertEqual(sensor.attributes["pressure_reference"], level)
            self.assertEqual(sensor.attributes["averaging_period_seconds"], period)
            self.assertNotIn("state_class", sensor.attributes)
        registry = er.async_get(self.hass)
        registry.async_update_entity_options(
            self.ids["sea_level_pressure"], "sensor", {"unit_of_measurement": "kPa"}
        )
        await self.hass.async_block_till_done()
        self.assertAlmostEqual(float(self.sensor("sea_level_pressure").state), 102.61)
        self.assertEqual(
            self.sensor("station_pressure").attributes["unit_of_measurement"], "hPa"
        )

    async def test_captured_pressure_late_fields_at_same_timestamp(self):
        cases = await self.load_pressure_capture("p:null_to_numeric")
        for index, case in enumerate(cases):
            # Remap original station 3470 only for the fixed-pilot HTTP harness.
            self.response = [dict(case["row"], station=1474)]
            self.test_now = datetime.fromisoformat(case["received_utc"]).timestamp()
            await self.fetch()
            for field, expected in (
                ("sea_level_pressure", "1023.55"),
                ("station_pressure", "1020.4"),
            ):
                self.assertEqual(
                    self.sensor(field).state, expected if index else "unknown"
                )

    async def test_captured_station_pressure_does_not_fill_sea_level(self):
        (case,) = await self.load_pressure_capture("ps:without_p")
        self.response = [dict(case["row"], station=1474)]
        await self.fetch()
        self.assertEqual(self.sensor("sea_level_pressure").state, "unknown")
        self.assertEqual(self.sensor("station_pressure").state, "950.0")

    async def test_pressure_missing_retention_quality_rejection_and_independent_expiry(
        self,
    ):
        await self.setup_pilot()
        stamp = self.sensor("sea_level_pressure").attributes["observation_time"]
        self.response[0].update(time=datetime.now(UTC).isoformat(), p=None, ps=1001)
        await self.fetch()
        self.assertEqual(self.sensor("sea_level_pressure").state, "1005.25")
        self.assertEqual(
            self.sensor("sea_level_pressure").attributes["observation_time"], stamp
        )
        self.assertEqual(
            self.sensor("sea_level_pressure_data_status").state, "retained"
        )
        self.coordinator.states["sea_level_pressure"].sample.expiry_deadline = (
            self.hass.loop.time() + 0.02
        )
        self.coordinator._publish()
        await asyncio.sleep(0.06)
        self.assertEqual(self.sensor("sea_level_pressure").state, "unavailable")
        self.assertEqual(self.sensor("station_pressure").state, "1001")
        self.response[0]["ps"] = 0
        await self.fetch()
        self.assertEqual(self.sensor("station_pressure").state, "unknown")
        self.assertEqual(
            self.sensor("station_pressure_data_status").attributes["rejected_value"], 0
        )

    async def station_flow(self, station):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "feeds"}
        )
        form = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "temperature"}
        )
        return await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"station_id": str(station)}
        )

    async def setup_station_captures(self):
        evidence = json.loads(
            (ROOT / "tests/fixtures/basic-observations.json").read_text()
        )
        self.station_rows = {
            row["station"]: row for row in evidence["metadata"]["rows"]
        }
        self.response = []
        await self.setup_pilot()
        self.station_entries = {1474: self.entry}
        for station in (31475, 3470, 3229):
            result = await self.station_flow(station)
            self.assertEqual(result["type"], "create_entry")
            await self.hass.async_block_till_done()
            self.station_entries[station] = result["result"]
        self.station_ids = {
            station: {
                e.unique_id.rsplit("official_aws_10min_", 1)[1]: e.entity_id
                for e in er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
            }
            for station, entry in self.station_entries.items()
        }
        self.capture_now = 0
        for entry in self.station_entries.values():
            entry.runtime_data.now = lambda: self.capture_now
        return evidence

    async def deliver_station_capture(self, case):
        station = case["row"]["station"]
        self.capture_now = datetime.fromisoformat(case["received_utc"]).timestamp()
        if station == 1474:
            self.response = [case["row"]]
        else:
            self.station_responses[station] = [case["row"]]
        coordinator = self.station_entries[station].runtime_data
        coordinator.gate.next_allowed = 0
        await coordinator.async_refresh()
        await self.hass.async_block_till_done()

    def station_sensor(self, station, field):
        if field == "temperature_data_status":
            field = "data_status"
        return self.hass.states.get(self.station_ids[station][field])

    async def test_new_stations_individual_basic_responses_through_ha(self):
        from custom_components.vedur_is.temperature import FIELDS

        probe = json.loads(
            (ROOT / "tests/fixtures/station-admission.json").read_text()
        )["probe"]
        for sid in probe["station_ids"]:
            with self.subTest(station=sid):
                self.station_rows[sid] = json.loads(probe["metadata"][str(sid)]["body"])
                result = await self.station_flow(sid)
                self.assertEqual(result["type"], "create_entry")
                await self.hass.async_block_till_done()
                entry = result["result"]
                coordinator = entry.runtime_data
                case = probe["individual"][str(sid)]
                now = datetime.fromisoformat(case["received_utc"]).timestamp()
                coordinator.now = lambda now=now: now
                self.station_responses[sid] = json.loads(case["body"])
                coordinator.gate.next_allowed = 0
                await coordinator.async_refresh()
                await self.hass.async_block_till_done()
                row = self.station_responses[sid][0]
                entries = er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
                self.assertEqual(len(entries), 24)
                for field, key in FIELDS.items():
                    entity_id = next(
                        e.entity_id
                        for e in entries
                        if e.unique_id == f"pilot_{sid}_official_aws_10min_{field}"
                    )
                    state = self.hass.states.get(entity_id)
                    self.assertEqual(state.attributes["station_id"], sid)
                    self.assertEqual(
                        state.attributes["station_owner"],
                        self.station_rows[sid]["owner"],
                    )
                    if row[key] is None:
                        self.assertEqual(state.state, "unknown")
                    else:
                        self.assertEqual(float(state.state), row[key])
                        self.assertEqual(
                            state.attributes["observation_time"], row["time"] + "+00:00"
                        )
                ids = {e.unique_id: e.entity_id for e in entries}
                await self.hass.config_entries.async_reload(entry.entry_id)
                await self.hass.async_block_till_done()
                self.assertEqual(
                    ids,
                    {
                        e.unique_id: e.entity_id
                        for e in er.async_entries_for_config_entry(
                            er.async_get(self.hass), entry.entry_id
                        )
                    },
                )

    async def test_four_real_station_rows_providers_and_fields_without_remapping(self):
        from custom_components.vedur_is.temperature import FIELDS

        evidence = await self.setup_station_captures()
        self.assertEqual(self.metadata_requests, 4)
        self.assertEqual(len(self.requests), 4)
        for case in evidence["examples"]:
            if case["request_id"] != 1:
                continue
            await self.deliver_station_capture(case)
            station, row = case["row"]["station"], case["row"]
            for field, key in FIELDS.items():
                sensor = self.station_sensor(station, field)
                if row[key] is None:
                    self.assertEqual(sensor.state, "unknown")
                else:
                    self.assertEqual(float(sensor.state), row[key])
                    self.assertEqual(
                        sensor.attributes["observation_time"], row["time"] + "+00:00"
                    )
                self.assertEqual(sensor.attributes["station_id"], station)
                self.assertEqual(
                    sensor.attributes["station_owner"],
                    self.station_rows[station]["owner"],
                )
        self.assertEqual(
            len({eid for ids in self.station_ids.values() for eid in ids.values()}), 96
        )
        self.assertEqual(
            self.station_sensor(31475, "sea_level_pressure").state, "unknown"
        )
        self.assertEqual(self.station_sensor(3229, "wind_gust").state, "unknown")
        self.assertEqual(len(self.requests), 8)

    async def test_real_station_late_fields_and_quality_do_not_affect_neighbours(self):
        evidence = await self.setup_station_captures()
        for case in evidence["examples"]:
            if case["request_id"] == 1:
                await self.deliver_station_capture(case)
        for request_id, expected in ((1202, "9.5"), (1242, "10.1")):
            case = next(
                c
                for c in evidence["examples"]
                if c["request_id"] == request_id and c["row"]["station"] == 3470
            )
            await self.deliver_station_capture(case)
            # The initial sample is now stale, so a null cannot display 9.5.
            self.assertEqual(
                self.station_sensor(3470, "temperature").state,
                "unavailable" if request_id == 1202 else expected,
            )
        quality = next(
            c
            for c in evidence["examples"]
            if c["request_id"] == 71966 and c["row"]["station"] == 31475
        )
        await self.deliver_station_capture(quality)
        self.assertEqual(self.station_sensor(31475, "humidity").state, "unknown")
        self.assertEqual(
            self.station_sensor(31475, "humidity_data_status").attributes[
                "rejected_value"
            ],
            101,
        )
        self.assertEqual(self.station_sensor(31475, "temperature").state, "6.88")
        # Separate coordinators never acquire the other station's values.
        self.assertEqual(
            self.station_entries[1474].runtime_data.states["temperature"].sample.value,
            8.9,
        )

    async def test_station_flow_bounds_duplicates_cache_and_removal(self):
        await self.setup_station_captures()
        requests, metadata = len(self.requests), self.metadata_requests
        duplicate = await self.station_flow(31475)
        self.assertEqual(duplicate["type"], "abort")
        self.assertEqual(duplicate["reason"], "already_configured")
        with self.assertRaises(InvalidData):
            await self.station_flow(2862)
        self.assertEqual(self.metadata_requests, metadata)
        self.assertEqual(len(self.requests), requests)
        entry = self.station_entries[31475]
        coordinator = entry.runtime_data
        await self.hass.config_entries.async_remove(entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertTrue(coordinator._stopped)
        self.assertFalse(
            er.async_entries_for_config_entry(er.async_get(self.hass), entry.entry_id)
        )
        self.assertEqual(
            len(
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), self.entry.entry_id
                )
            ),
            24,
        )
        result = await self.station_flow(31475)
        self.assertEqual(result["type"], "create_entry")
        await self.hass.async_block_till_done()
        self.assertEqual(
            self.metadata_requests, metadata, "Reuse only that station's metadata cache"
        )
        self.assertEqual(
            len(self.requests),
            requests,
            "Remove/re-add must retain that station's request gate",
        )

    async def test_station_failure_and_reload_are_isolated(self):
        evidence = await self.setup_station_captures()
        for case in evidence["examples"]:
            if case["request_id"] == 1:
                await self.deliver_station_capture(case)
        entry = self.station_entries[31475]
        other = self.station_entries[3470].runtime_data
        other_gate = other.gate.next_allowed
        self.station_http_statuses[31475] = 503
        entry.runtime_data.gate.next_allowed = 0
        await entry.runtime_data.async_refresh()
        self.assertEqual(
            self.station_sensor(31475, "temperature_data_status").state, "retained"
        )
        self.assertEqual(
            self.station_sensor(3470, "temperature_data_status").state, "current"
        )
        self.assertEqual(other.gate.next_allowed, other_gate)
        requests = len(self.requests)
        ids = dict(self.station_ids[31475])
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(len(self.requests), requests)
        registered = {
            e.unique_id.rsplit("official_aws_10min_", 1)[1]: e.entity_id
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
        }
        self.assertEqual(ids, registered)
        self.assertEqual(self.station_sensor(31475, "temperature").state, "unavailable")
        self.assertEqual(self.station_sensor(3470, "temperature").state, "9.5")

    async def test_metadata_retry_keeps_selected_station_not_default(self):
        evidence = json.loads(
            (ROOT / "tests/fixtures/basic-observations.json").read_text()
        )
        self.station_rows = {
            row["station"]: row for row in evidence["metadata"]["rows"]
        }
        self.metadata_status = 503
        form = await self.station_flow(31475)
        self.assertEqual(form["errors"], {"base": "cannot_connect"})
        self.assertEqual(form["data_schema"]({})["station_id"], "31475")
        self.metadata_status = 200
        self.hass.data["vedur_is"]["metadata"][31475]["retry_at"] = 0
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {}
        )
        self.assertEqual(result["type"], "create_entry")
        await self.hass.async_block_till_done()
        self.assertEqual(result["result"].data["station"]["station"], 31475)
        self.assertEqual(
            self.requests, [{"station_id": "31475", "parameters": "basic"}]
        )
