"""Real HTTP -> CAP parser/cache -> actual HA entities. No production access."""

import asyncio
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from unittest.mock import patch

try:
    from aiohttp import ClientSession, web
    from homeassistant import bootstrap, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import InvalidData
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from homeassistant.setup import async_setup_component

    from custom_components.vedur_is.cap import InvalidCap, identity, parse_message
    from custom_components.vedur_is.cap_coordinator import (
        RETIRE_SECONDS,
        CapCoordinator,
    )
    from custom_components.vedur_is.cap_location import MAX_POSITION_AGE, local_alerts
    from custom_components.vedur_is.cap_sensor import CapSensor
    from custom_components.vedur_is.location import Coordinates
except ModuleNotFoundError as err:
    if err.name not in {"homeassistant", "aiohttp"}:
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True

ROOT = Path(__file__).resolve().parents[1]
CAPTURE = json.loads((ROOT / "tests/fixtures/cap-pilot-20261113.json").read_text())
CAPTURE_TIME = datetime.fromisoformat(CAPTURE["index"]["received_utc"]).timestamp()
NOVEMBER_24 = json.loads((ROOT / "tests/fixtures/cap-20261124.json").read_text())


def ref(payload):
    return {key: payload["alert"][key] for key in ("sender", "identifier", "sent")}


def synthetic(kind="Alert", *, ident="synthetic", references=None):
    payload = deepcopy(CAPTURE["messages"][0]["body"])
    row = payload["alert"]
    row.update(identifier=ident, msgType=kind, sent="2026-11-13T12:00:00+00:00")
    row.pop("references", None)
    if references:
        row["references"] = " ".join(
            ",".join(item[key] for key in ("sender", "identifier", "sent"))
            for item in references
        )
    return payload


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class CapRuntimeTests(unittest.IsolatedAsyncioTestCase):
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
        self.wall, self.mono = CAPTURE_TIME, 1000
        self.index = deepcopy(CAPTURE["index"]["body"])
        self.bodies = {
            item["body"]["alert"]["identifier"]: deepcopy(item["body"])
            for item in [*CAPTURE["messages"], CAPTURE["predecessor"]]
        }
        self.index_status = 200
        self.detail_status = 200
        self.headers = {}
        self.requests = []
        self.block = None
        self.bad_json = False
        app = web.Application()
        app.router.add_get("/capbroker/active/category/Met", self.serve_index)
        app.router.add_get("/unexpected", self.redirect_target)
        app.router.add_get(
            "/capbroker/sender/{sender}/identifier/{identifier}/sent/{sent}/json",
            self.serve_message,
        )
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Isolated CAP test", "country": "IS"}}, self.hass
        )
        self.session = ClientSession()

        def coordinator(*args):
            result = CapCoordinator(*args)
            result.now = lambda: self.wall
            result.monotonic = lambda: self.mono
            result.jitter = lambda: 0
            return result

        self.patches = [
            patch(
                "custom_components.vedur_is.cap_api.BASE_URL",
                f"http://127.0.0.1:{port}",
            ),
            patch(
                "custom_components.vedur_is.async_get_clientsession",
                return_value=self.session,
            ),
            patch("custom_components.vedur_is.CapCoordinator", side_effect=coordinator),
        ]
        for item in self.patches:
            item.start()

    async def asyncTearDown(self):
        if self.block:
            self.block.set()
        await self.hass.async_stop(force=True)
        await self.runner.cleanup()
        for item in self.patches:
            item.stop()
        await self.session.close()
        self.temp.cleanup()

    async def serve_index(self, request):
        self.requests.append("index")
        if self.block:
            await self.block.wait()
        if self.bad_json:
            return web.Response(body=b"<html>gateway failure</html>")
        if self.index_status == 204:
            return web.Response(status=204)
        return web.json_response(
            self.index, status=self.index_status, headers=self.headers
        )

    async def serve_message(self, request):
        ident = request.match_info["identifier"]
        self.requests.append(ident)
        return web.json_response(
            self.bodies[ident], status=self.detail_status, headers=self.headers
        )

    async def redirect_target(self, request):
        self.requests.append("redirect_target")
        return web.json_response([])

    async def setup_cap(self, language="en", *, diagnostics=True, person=None):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertEqual(flow["type"], "menu")
        flow = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": "alerts"}
        )
        def sensor(entry, kind):
            entity = CapSensor(entry, kind)
            if diagnostics:
                entity._attr_entity_registry_enabled_default = True
            return entity

        with patch("custom_components.vedur_is.cap_sensor.CapSensor", side_effect=sensor):
            user_input = {"language": language}
            if person:
                user_input["alert_locations"] = [person]
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], user_input
            )
            self.assertEqual(result["type"], "create_entry")
            self.entry = result["result"]
            await self.hass.async_block_till_done()
        self.coordinator = self.entry.runtime_data
        self.ids = {
            item.unique_id.removeprefix("cap_iceland_"): item.entity_id
            for item in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }
        self.assertEqual(
            set(self.ids),
            {"active", "upcoming", "feed_status", "last_success"}
            | ({f"local_{person}"} if person else set()),
        )
        if person:
            self.ids["local"] = self.ids[f"local_{person}"]

    def state(self, kind):
        return self.hass.states.get(self.ids[kind])

    async def test_diagnostics_are_disabled_for_new_alert_entries(self):
        await self.setup_cap(diagnostics=False)
        registry = er.async_get(self.hass)
        for kind in ("feed_status", "last_success"):
            self.assertEqual(
                registry.async_get(self.ids[kind]).disabled_by,
                er.RegistryEntryDisabler.INTEGRATION,
            )
            self.assertIsNone(self.state(kind))
        self.assertEqual(self.state("active").state, "6")

    async def fetch(self):
        self.coordinator.gate.next_allowed = 0
        await self.coordinator.async_refresh()
        await self.hass.async_block_till_done()

    def install(self, *payloads):
        self.index = [ref(payload) for payload in payloads]
        for payload in payloads:
            self.bodies[payload["alert"]["identifier"]] = payload

    def position(self, entity_id, lat, lon, *, age=0, **attrs):
        self.hass.states.async_set(
            entity_id,
            "not_home",
            {"latitude": lat, "longitude": lon, **attrs},
            timestamp=self.wall - age,
        )

    async def test_local_alerts_follow_a_person_through_archived_warning_areas(self):
        self.position("person.traveller", 66.07, -23.13)
        await self.setup_cap(person="person.traveller")
        requests = list(self.requests)
        local = self.state("local")
        self.assertEqual(local.state, "1")
        self.assertEqual(local.attributes["alerts"][0]["area_names"], ["Westfjords"])
        self.assertEqual(local.attributes["alerts"][0]["phase"], "active")
        self.assertNotIn("latitude", local.attributes)
        self.assertNotIn("longitude", local.attributes)

        self.position("person.traveller", 64.15, -21.95)
        await self.hass.async_block_till_done()
        local = self.state("local")
        self.assertEqual(local.state, "1")
        self.assertEqual(
            local.attributes["alerts"][0]["area_names"], ["Faxafloi - Southwest Iceland"]
        )
        self.position("person.traveller", 48.85, 2.35)
        await self.hass.async_block_till_done()
        self.assertEqual(self.state("local").state, "0")
        self.assertEqual(self.state("active").state, "6")
        self.assertEqual(self.requests, requests)

    async def test_local_alerts_distinguish_missing_position_boundary_and_failed_feed(self):
        warning = synthetic()
        for info in warning["alert"]["info"]:
            info["area"] = {"areaDesc": "No polygon"}
        self.install(warning, CAPTURE["messages"][0]["body"])
        self.position("person.traveller", 66.07, -23.13, source="device_tracker.phone")
        await self.setup_cap(person="person.traveller")
        self.assertEqual(self.state("local").state, "unknown")
        self.assertEqual(self.state("local").attributes["location_status"], "missing")

        self.position("device_tracker.phone", 66.07, -23.13, age=MAX_POSITION_AGE + 1)
        self.coordinator._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.state("local").attributes["location_status"], "stale")

        self.position("device_tracker.phone", 66.07, -23.13, battery_level=95)
        self.coordinator._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.state("local").attributes["location_status"], "stale")

        self.position("device_tracker.phone", 66.071, -23.13)
        self.coordinator._publish()
        await self.hass.async_block_till_done()
        local = self.state("local")
        self.assertEqual(local.state, "unknown")
        self.assertEqual(local.attributes["unresolved_coverage_count"], 1)
        self.assertEqual(len(local.attributes["alerts"]), 1)

        self.index_status = 503
        await self.fetch()
        self.assertEqual(self.state("local").state, "unavailable")
        self.assertFalse(self.state("local").attributes.get("alerts"))

    async def test_empty_warning_areas_are_not_a_local_all_clear(self):
        warning = synthetic()
        for info in warning["alert"]["info"]:
            info["area"] = []
        self.install(warning)
        self.position("person.traveller", 66.07, -23.13)
        await self.setup_cap(person="person.traveller")
        self.assertEqual(self.state("active").state, "1")
        local = self.state("local")
        self.assertEqual(local.state, "unknown")
        self.assertEqual(local.attributes["unresolved_coverage_count"], 1)

    async def test_reload_does_not_turn_tracker_metadata_into_a_new_fix(self):
        person, tracker = "person.traveller", "device_tracker.phone"
        self.position(person, 66.07, -23.13, source=tracker)
        self.position(tracker, 66.07, -23.13, age=MAX_POSITION_AGE + 1)
        await self.setup_cap(person=person)
        self.assertEqual(self.state("local").attributes["location_status"], "stale")
        self.position(tracker, 66.07, -23.13, battery_level=95)
        self.assertTrue(await self.hass.config_entries.async_reload(self.entry.entry_id))
        await self.hass.async_block_till_done()
        self.assertEqual(self.state("local").state, "unknown")
        self.assertEqual(self.state("local").attributes["location_status"], "stale")
        self.position(tracker, 66.071, -23.13, battery_level=95)
        self.entry.runtime_data._publish()
        self.assertEqual(self.state("local").state, "1")
        history = self.entry.runtime_data.history
        await self.hass.config_entries.async_remove(self.entry.entry_id)
        self.assertFalse(history.fixes)

    async def test_multiple_targets_share_feed_and_can_be_removed_independently(self):
        await self.setup_cap()
        self.position("person.traveller", 66.07, -23.13)
        self.position("person.alice", 48.85, 2.35)
        self.position("zone.home", 64.15, -21.95, age=86400, friendly_name="Home")
        self.position("zone.cabin", 66.07, -23.13, age=86400)
        registry = er.async_get(self.hass)

        async def configure(*targets):
            flow = await self.hass.config_entries.flow.async_init(
                "vedur_is",
                context={"source": "reconfigure", "entry_id": self.entry.entry_id},
            )
            self.assertEqual(flow["step_id"], "reconfigure_alerts")
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {"language": "en", "alert_locations": list(targets)}
            )
            await self.hass.async_block_till_done()
            return result

        with self.assertRaises(InvalidData):
            await configure("device_tracker.bad")
        count = len(self.requests)
        received = self.coordinator.last_success
        update = await configure(
            "person.traveller", "person.alice", "zone.home", "zone.cabin"
        )
        self.assertEqual(update["reason"], "reconfigure_successful")
        await self.hass.async_block_till_done()
        self.coordinator = self.entry.runtime_data
        self.assertEqual(self.coordinator.last_success, received)
        self.assertEqual(len(self.requests), count)
        self.assertEqual(self.state("active").state, "6")

        def entity(source):
            return registry.async_get_entity_id(
                "sensor", "vedur_is", f"cap_iceland_local_{source}"
            )

        ids = {
            source: entity(source)
            for source in (
                "person.traveller",
                "person.alice",
                "zone.home",
                "zone.cabin",
            )
        }
        for source, count_value in (
            ("person.traveller", "1"),
            ("person.alice", "0"),
            ("zone.home", "1"),
            ("zone.cabin", "1"),
        ):
            state = self.hass.states.get(ids[source])
            self.assertEqual(state.state, count_value)
            self.assertEqual(state.attributes["location_entity_id"], source)
        self.assertIn("Home", self.hass.states.get(ids["zone.home"]).name)
        self.position("person.alice", 66.07, -23.13)
        await self.hass.async_block_till_done()
        self.assertEqual(self.hass.states.get(ids["person.alice"]).state, "1")
        update = await configure("zone.home", "person.alice")
        self.assertEqual(update["reason"], "reconfigure_successful")
        for source in ("person.traveller", "zone.cabin"):
            self.assertNotIn(source, self.entry.runtime_data.history.fixes)
            self.assertIsNone(registry.async_get(ids[source]))
            self.assertIsNone(self.hass.states.get(ids[source]))
        self.assertEqual(entity("zone.home"), ids["zone.home"])
        self.assertEqual(entity("person.alice"), ids["person.alice"])
        self.assertIsNotNone(self.hass.states.get(ids["zone.home"]))
        self.hass.states.async_remove("zone.home")
        await self.hass.async_block_till_done()
        self.assertEqual(self.hass.states.get(ids["zone.home"]).state, "unknown")
        self.coordinator = self.entry.runtime_data
        self.assertEqual(len(self.requests), count)
        self.assertEqual(self.state("active").state, "6")

    async def test_reconfiguring_keeps_existing_single_person_sensor(self):
        await self.setup_cap()
        self.position("person.traveller", 66.07, -23.13)
        self.position("zone.home", 64.15, -21.95)
        self.hass.config_entries.async_update_entry(
            self.entry, options={"alert_person": "person.traveller"}
        )
        self.assertTrue(
            await self.hass.config_entries.async_reload(self.entry.entry_id)
        )
        await self.hass.async_block_till_done()
        registry = er.async_get(self.hass)
        original_id = registry.async_get_entity_id(
            "sensor", "vedur_is", "cap_iceland_local"
        )
        self.assertEqual(self.hass.states.get(original_id).state, "1")
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is",
            context={"source": "reconfigure", "entry_id": self.entry.entry_id},
        )
        field = next(
            k for k in flow["data_schema"].schema if k.schema == "alert_locations"
        )
        self.assertEqual(field.description["suggested_value"], ["person.traveller"])
        update = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"],
            {"language": "en", "alert_locations": ["zone.home", "person.traveller"]},
        )
        self.assertEqual(update["reason"], "reconfigure_successful")
        await self.hass.async_block_till_done()
        self.assertEqual(
            registry.async_get_entity_id("sensor", "vedur_is", "cap_iceland_local"),
            original_id,
        )
        self.assertEqual(
            self.hass.states.get(original_id).attributes["person_entity_id"],
            "person.traveller",
        )

    async def test_local_alert_blueprint_notifies_on_entry_new_warning_and_upgrade(self):
        blueprint_path = "vedur_is/notify_local_alerts.yaml"
        blueprint = Path(self.temp.name, "blueprints", "automation", blueprint_path)
        blueprint.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "blueprints" / "automation" / blueprint_path, blueprint)

        first = synthetic(ident="first")
        now = datetime.fromtimestamp(self.wall, UTC)
        for info in first["alert"]["info"]:
            info["onset"] = (now + timedelta(minutes=1)).isoformat()
        self.install(first)
        self.position("person.traveller", 48.85, 2.35)
        await self.setup_cap(person="person.traveller")
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.entry.entry_id, identifiers={("mobile_app", "phone")}
        )
        notifications = []

        async def notify(call):
            notifications.append(call.data["message"])

        self.hass.services.async_register("notify", "local_alert_phone", notify)
        config = {
            "automation": [
                {
                    "id": "local_alert_notifications",
                    "alias": "Local alert notifications",
                    "use_blueprint": {
                        "path": blueprint_path,
                        "input": {
                            "alerts_sensor": self.ids["local"],
                            "phone": device.id,
                        },
                    },
                }
            ]
        }
        Path(self.temp.name, "configuration.yaml").write_text(json.dumps(config))
        self.assertTrue(await async_setup_component(self.hass, "automation", config))
        await self.hass.async_start()
        await self.hass.services.async_call("automation", "reload", blocking=True)
        await self.hass.async_block_till_done()
        automation = self.hass.states.get("automation.local_alert_notifications")
        self.assertIsNotNone(automation, self.hass.states.async_entity_ids("automation"))
        self.assertEqual(automation.state, "on", automation.attributes)

        mobile = "homeassistant.components.mobile_app.device_action"
        with (
            patch(f"{mobile}.webhook_id_from_device_id", return_value="phone"),
            patch(f"{mobile}.get_notify_service", return_value="local_alert_phone"),
        ):
            self.position("person.traveller", 66.07, -23.13)
            await self.hass.async_block_till_done()
            self.assertEqual(self.state("local").state, "1")
            self.assertEqual(notifications, ["North snowstorm"])

            self.wall += 61
            self.coordinator._publish()
            await self.hass.async_block_till_done()
            self.assertEqual(notifications, ["North snowstorm"])

            second = synthetic(ident="second")
            for info in second["alert"]["info"]:
                info["headline"] = "Another warning"
            self.install(first, second)
            await self.fetch()
            self.assertEqual(notifications, ["North snowstorm", "Another warning"])

            update = synthetic("Update", ident="first-update", references=[ref(first)])
            update["alert"]["sent"] = (now - timedelta(minutes=1)).isoformat()
            self.install(update, second)
            await self.fetch()
            self.assertEqual(len(notifications), 2)

            upgraded = synthetic("Update", ident="upgraded", references=[ref(update)])
            upgraded["alert"]["sent"] = now.isoformat()
            for info in upgraded["alert"]["info"]:
                info.update(severity="Extreme", headline="Upgraded warning")
            self.install(upgraded, second)
            await self.fetch()
            self.assertEqual(notifications[-1], "Upgraded warning")
            self.assertEqual(len(notifications), 3)

    async def test_live_capture_to_ha_counts_and_original_fields(self):
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "6")
        self.assertEqual(self.state("upcoming").state, "8")
        self.assertEqual(self.state("feed_status").state, "current")
        self.assertEqual(len(self.requests), 15)
        details = self.state("active").attributes["alerts"]
        first = next(
            item
            for item in details
            if item["identifier"]
            == CAPTURE["messages"][0]["body"]["alert"]["identifier"]
        )
        source = CAPTURE["messages"][0]["body"]["alert"]["info"][1]
        self.assertEqual(first["description"], source["description"])
        self.assertEqual(first["responseType"], "AllClear", "Not a cancellation")
        self.assertEqual(first["areas"][0]["areaDesc"], "Westfjords")
        self.assertEqual(first["severity"], "Moderate")
        self.assertNotIn("state_class", self.state("active").attributes)
        await self.fetch()
        self.assertEqual(len(self.requests), 16, "Full messages should be cached")

    async def test_real_update_supersedes_predecessor_even_if_index_contains_both(self):
        previous = CAPTURE["predecessor"]["body"]
        current = CAPTURE["messages"][0]["body"]
        self.install(previous)
        await self.setup_cap()
        self.install(previous, current)
        await self.fetch()
        shown = self.state("active").attributes["alerts"]
        self.assertEqual(
            [item["identifier"] for item in shown], [current["alert"]["identifier"]]
        )
        self.install(previous)
        await self.fetch()
        self.assertEqual(
            self.state("active").state, "0", "Old identity must not revive"
        )

    async def test_captured_november_24_revisions_and_next_day_boundaries(self):
        def at(stamp):
            new = datetime.fromisoformat(stamp).timestamp()
            self.mono += new - self.wall
            self.wall = new

        def snapshot(label):
            capture = NOVEMBER_24[label]
            self.install(*(message["body"] for message in capture["messages"]))
            self.index = capture["index"]["body"]
            at(capture["index"]["received_utc"])

        snapshot("initial")
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(self.state("upcoming").state, "4")

        snapshot("revised")
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(self.state("upcoming").state, "1")
        [warning] = self.state("upcoming").attributes["alerts"]
        self.assertEqual(warning["headline"], "Southeast severe gale")
        self.assertEqual(
            warning["parameter"], {"valueName": "Color", "value": "Yellow"}
        )
        self.assertEqual(warning["color"], "yellow")
        self.assertEqual(
            warning["icon_url"], "https://cdn.vedur.is/cap/v1/icons/yellow_wind.png"
        )
        self.assertEqual(
            self.state("upcoming").attributes["alert_highest_color"], "yellow"
        )
        self.assertEqual(
            self.state("upcoming").attributes["alert_highest_severity"], "moderate"
        )
        self.assertIsNone(self.state("active").attributes["alert_highest_color"])
        self.assertEqual(
            warning["areas"][0]["areaDesc"],
            "Central highlands - Uninhabited part of Iceland",
        )
        self.assertEqual(warning["message_type"], "Update")
        self.assertEqual(warning["onset"], "2026-11-25T18:00:00+00:00")
        self.assertEqual(warning["expires"], "2026-11-25T23:00:00+00:00")

        # Synthetic fresh polls of the unchanged bulletin at the real boundaries.
        at("2026-11-25T17:59:59+00:00")
        await self.fetch()
        prior = len(self.requests)
        at(warning["onset"])
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "1")
        self.assertEqual(self.state("upcoming").state, "0")
        self.assertEqual(len(self.requests), prior)

        at("2026-11-25T22:59:59+00:00")
        await self.fetch()
        self.assertEqual(self.state("active").state, "1")
        prior = len(self.requests)
        at(warning["expires"])
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(self.state("upcoming").state, "0")
        self.assertEqual(self.state("feed_status").state, "current")
        self.assertEqual(len(self.requests), prior)

    async def test_captured_one_minute_update_transitions_without_extra_poll(self):
        # The collector saved the detail, not an index sample inside its minute.
        self.install(NOVEMBER_24["short_update"]["body"])
        self.wall = datetime.fromisoformat("2026-11-24T21:25:59+00:00").timestamp()
        await self.setup_cap("is")
        self.assertEqual(self.state("upcoming").state, "1")
        prior = len(self.requests)
        self.wall += 1
        self.mono += 1
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "1")
        [warning] = self.state("active").attributes["alerts"]
        self.assertEqual(warning["areas"][0]["areaDesc"], "Breiðafjörður")
        self.assertEqual(warning["language"], "is-IS")
        self.wall += 60
        self.mono += 60
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(len(self.requests), prior)

    async def test_synthetic_cancel_and_test_cancel_do_not_conflate(self):
        original = synthetic()
        cancel = synthetic("Cancel", ident="cancel", references=[ref(original)])
        cancel["alert"].pop("info")
        self.install(original)
        await self.setup_cap()
        exercise = deepcopy(cancel)
        exercise["alert"].update(status="Test", identifier="test-cancel")
        self.install(original, exercise)
        await self.fetch()
        self.assertEqual(self.state("active").state, "1")
        self.install(original, cancel)
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")
        self.install(original)
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")

    async def test_reload_does_not_revive_captured_superseded_message(self):
        previous = CAPTURE["predecessor"]["body"]
        current = CAPTURE["messages"][0]["body"]
        self.install(previous)
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "1")
        self.install(previous, current)
        await self.fetch()
        self.assertEqual(self.state("active").state, "1")

        # Synthetic stale index after reload; the messages themselves are captures.
        self.install(previous)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(self.state("active").state, "1")
        self.coordinator = self.entry.runtime_data
        await self.fetch()
        self.assertEqual(self.state("feed_status").state, "current")
        self.assertEqual(self.state("active").state, "0")

    async def test_old_retirements_expire_unless_the_provider_still_indexes_them(self):
        prior = synthetic(ident="old")
        update = synthetic("Update", ident="update", references=[ref(prior)])
        self.install(prior, update)
        await self.setup_cap()
        history = self.coordinator.history
        key = identity(prior["alert"])
        self.assertIn(key, history.retired)
        for i in range(4200):
            history.retired[(key[0], f"expired-{i}", key[2])] = self.wall - 1
        self.wall += RETIRE_SECONDS + 1
        self.install(prior)
        await self.fetch()
        self.assertEqual(set(history.retired), {key})
        self.assertEqual(self.state("feed_status").state, "current")
        self.assertEqual(self.state("active").state, "0")
        self.install()
        await self.fetch()
        self.assertFalse(history.retired)
        self.assertEqual(self.state("feed_status").state, "current")

    async def test_reload_after_clock_rollback_does_not_revive_expired_message(self):
        original = synthetic()
        expires = datetime.fromtimestamp(self.wall + 60, UTC).isoformat()
        for info in original["alert"]["info"]:
            info["expires"] = expires
        self.install(original)
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "1")
        self.wall += 90
        self.mono += 90
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "0")

        self.wall -= 90
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.coordinator = self.entry.runtime_data
        await self.fetch()
        self.assertEqual(self.state("feed_status").state, "current")
        self.assertEqual(self.state("active").state, "0")

    async def test_empty_success_is_zero_but_null_partial_or_error_is_unavailable(self):
        await self.setup_cap()
        self.index = []
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")
        for payload in (None, {"status": 503}, [{"identifier": "broken"}]):
            self.index = payload
            await self.fetch()
            self.assertEqual(self.state("active").state, "unavailable")
            self.assertEqual(self.state("feed_status").state, "error")
        self.index_status = 204
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")

    async def test_redirect_never_becomes_an_all_clear(self):
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "6")
        self.index_status = 302
        self.headers = {"Location": "/unexpected", "Retry-After": "1800"}
        await self.fetch()
        self.assertNotIn("redirect_target", self.requests)
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("feed_status").attributes["last_error"], "http_302")
        self.assertEqual(self.coordinator.gate.next_allowed - self.mono, 1800)

    async def test_partial_detail_failure_never_publishes_partial_snapshot(self):
        await self.setup_cap()
        successful = self.state("last_success").state
        extra = synthetic(ident="new-alert")
        self.install(extra)
        self.detail_status = 503
        await self.fetch()
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("last_success").state, successful)
        self.assertEqual(len(self.coordinator.messages), 14)
        self.detail_status = 200
        await self.fetch()
        self.assertEqual(self.state("active").state, "1")

    async def test_onset_expiry_and_clock_correction_without_http(self):
        payload = synthetic()
        for info in payload["alert"]["info"]:
            info["onset"] = datetime.fromtimestamp(self.wall + 10, UTC).isoformat()
            info["expires"] = datetime.fromtimestamp(self.wall + 20, UTC).isoformat()
        self.install(payload)
        await self.setup_cap()
        self.assertEqual(self.state("upcoming").state, "1")
        requests = len(self.requests)
        self.wall += 10
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "1")
        self.assertEqual(self.state("upcoming").state, "0")
        self.wall += 10
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "0")
        self.wall -= 15
        self.coordinator._tick()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(len(self.requests), requests)

    async def test_cache_age_and_backoff_are_not_reset_by_entity_updates(self):
        await self.setup_cap()
        self.index_status, self.headers = 429, {"Retry-After": "3600"}
        await self.fetch()
        self.assertGreaterEqual(self.coordinator.gate.next_allowed, self.mono + 3600)
        count = len(self.requests)
        for _ in range(3):
            await self.coordinator.async_refresh()
        self.assertEqual(len(self.requests), count)
        self.assertEqual(self.state("active").state, "unavailable")
        self.index_status, self.headers = 200, {}
        http = self.coordinator.api.http
        with patch.object(http, "_clock", side_effect=lambda: monotonic() + 3601):
            await self.fetch()
        self.mono += 900
        self.coordinator.gate.next_allowed = self.mono + 300
        self.coordinator._tick()
        self.assertEqual(self.state("feed_status").state, "stale")
        self.assertEqual(self.state("active").state, "unavailable")

    async def test_language_and_duplicate_entry(self):
        await self.setup_cap("is")
        self.assertEqual(self.state("active").state, "6")
        self.assertTrue(
            all(
                item["language"] == "is-IS"
                for item in self.state("active").attributes["alerts"]
            )
        )
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertNotIn("alerts", flow["menu_options"])

    async def test_reload_after_failure_does_not_restore_previous_success(self):
        await self.setup_cap()
        self.index_status = 503
        await self.fetch()
        count = len(self.requests)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertEqual(len(self.requests), count)
        self.assertEqual(self.state("active").state, "unavailable")

    async def test_reload_preserves_ids_gate_and_original_expiry(self):
        await self.setup_cap()
        old = self.coordinator
        ids = dict(self.ids)
        count = len(self.requests)
        await self.hass.config_entries.async_reload(self.entry.entry_id)
        await self.hass.async_block_till_done()
        self.assertTrue(old._stopped)
        self.assertTrue(old._timer.cancelled())
        self.assertFalse(old.listeners)
        self.assertEqual(len(self.requests), count)
        self.coordinator = self.entry.runtime_data
        self.assertEqual(self.state("active").state, "6")
        self.assertEqual(self.coordinator._deadline, old._deadline)
        self.mono = old._deadline
        self.coordinator._publish()
        self.assertEqual(self.state("active").state, "unavailable")
        await self.fetch()
        self.assertEqual(self.state("active").state, "6")
        self.assertEqual(
            len(self.requests), count + 1, "Cached immutable messages survive reload"
        )
        reloaded_ids = {
            item.unique_id.removeprefix("cap_iceland_"): item.entity_id
            for item in er.async_entries_for_config_entry(
                er.async_get(self.hass), self.entry.entry_id
            )
        }
        self.assertEqual(ids, reloaded_ids)

    async def test_concurrent_refresh_and_unload_cancel_inflight(self):
        await self.setup_cap()
        self.block = asyncio.Event()
        self.coordinator.gate.next_allowed = 0
        tasks = [
            asyncio.create_task(self.coordinator.async_refresh()) for _ in range(3)
        ]
        for _ in range(100):
            if self.requests.count("index") == 2:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(self.requests.count("index"), 2)
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        self.assertTrue(
            all(isinstance(result, asyncio.CancelledError) for result in results)
        )
        self.assertTrue(self.coordinator._timer.cancelled())
        self.assertEqual(self.coordinator.gate.next_allowed, self.mono + 30)

    async def test_invalid_full_message_and_html_fail_closed(self):
        broken = synthetic()
        broken["alert"]["info"][0].pop("expires")
        self.install(broken)
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "unavailable")
        self.bad_json = True
        await self.fetch()
        self.assertEqual(
            self.state("feed_status").attributes["last_error"], "invalid_json"
        )

    async def test_startup_failure_is_unavailable_then_recovers(self):
        self.index_status = 503
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("last_success").state, "unknown")
        self.index_status = 200
        await self.fetch()
        self.assertEqual(self.state("active").state, "6")

    async def test_outage_is_logged_once_across_reload(self):
        self.index_status = 404
        with self.assertLogs("custom_components.vedur_is.coordinator", "INFO") as logs:
            await self.setup_cap()
            await self.hass.config_entries.async_reload(self.entry.entry_id)
            self.coordinator = self.entry.runtime_data
            await self.fetch()
            self.index_status = 200
            await self.fetch()
        self.assertEqual(
            [(r.levelname, r.getMessage()) for r in logs.records],
            [
                ("WARNING", "Error fetching weather alert data: http_404"),
                ("INFO", "Fetching weather alert data recovered"),
            ],
        )

    async def test_malformed_message_types_fail_closed_and_honour_retry_after(self):
        payload = synthetic()
        payload["alert"]["status"] = ["Actual"]
        self.install(payload)
        self.headers = {"Retry-After": "3600"}
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(
            self.state("feed_status").attributes["last_error"], "invalid_status"
        )
        self.assertGreaterEqual(self.coordinator.gate.next_allowed, self.mono + 3600)

    async def test_future_sent_and_duplicate_index(self):
        payload = synthetic()
        payload["alert"]["sent"] = datetime.fromtimestamp(
            self.wall + 3600, UTC
        ).isoformat()
        for info in payload["alert"]["info"]:
            info["expires"] = datetime.fromtimestamp(self.wall + 7200, UTC).isoformat()
        self.install(payload)
        await self.setup_cap()
        self.assertEqual(
            self.state("feed_status").attributes["last_error"], "future_sent_time"
        )
        payload = synthetic(ident="valid")
        self.install(payload, payload)
        await self.fetch()
        self.assertEqual(self.state("active").state, "1")
        self.assertEqual(self.requests.count("valid"), 1)

    async def test_clock_timers_run_while_snapshot_request_is_hung(self):
        payload = synthetic()
        for info in payload["alert"]["info"]:
            info["onset"] = datetime.fromtimestamp(self.wall - 1, UTC).isoformat()
            info["expires"] = datetime.fromtimestamp(self.wall + 0.2, UTC).isoformat()
        self.install(payload)
        await self.setup_cap()
        self.assertEqual(self.state("active").state, "1")
        start = self.hass.loop.time()
        self.coordinator.now = lambda: self.wall + self.hass.loop.time() - start
        self.coordinator._publish()
        self.block = asyncio.Event()
        self.coordinator.gate.next_allowed = 0
        task = asyncio.create_task(self.coordinator.async_refresh())
        await asyncio.sleep(0.3)
        self.assertFalse(task.done())
        self.assertEqual(self.state("active").state, "0")
        self.coordinator.monotonic = self.hass.loop.time
        self.coordinator._deadline = self.hass.loop.time() + 0.05
        self.coordinator._publish()
        await asyncio.sleep(0.1)
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("feed_status").state, "stale")
        self.block.set()
        await task

    async def test_http_timeout_does_not_publish_zero(self):
        await self.setup_cap()
        self.block = asyncio.Event()
        with patch("custom_components.vedur_is.api.REQUEST_TIMEOUT", 0.02):
            await self.fetch()
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("feed_status").attributes["last_error"], "timeout")

    async def test_detail_cache_revalidation_and_index_withdrawal(self):
        await self.setup_cap()
        self.coordinator.api.cache = type(self.coordinator.api.cache)(
            (key, (0, value[1])) for key, value in self.coordinator.api.cache.items()
        )
        count = len(self.requests)
        await self.fetch()
        self.assertEqual(len(self.requests), count + 15)
        self.index = []
        await self.fetch()
        self.assertEqual(self.state("active").state, "0")
        self.assertEqual(self.state("upcoming").state, "0")
        self.assertEqual(self.coordinator.messages, ())

    async def test_restart_does_not_restore_alert_count_when_api_fails(self):
        await self.setup_cap()
        original_ids = dict(self.ids)
        with self.assertNoLogs("homeassistant.core", level="ERROR"):
            await self.hass.async_stop(force=True)
        self.assertIsNone(self.coordinator._stop_listener)
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.index_status = 503
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Isolated CAP test", "country": "IS"}}, self.hass
        )
        await self.hass.async_block_till_done()
        entries = self.hass.config_entries.async_entries("vedur_is")
        self.assertEqual(len(entries), 1)
        registry_ids = {
            item.entity_id
            for item in er.async_entries_for_config_entry(
                er.async_get(self.hass), entries[0].entry_id
            )
        }
        self.assertEqual(registry_ids, set(original_ids.values()))
        self.assertEqual(self.state("active").state, "unavailable")
        self.assertEqual(self.state("last_success").state, "unknown")


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class CapContractTests(unittest.TestCase):
    def test_area_matching_includes_edges_and_distinguishes_unknown_coverage(self):
        origin = Coordinates(64, -21)

        def result(**area):
            alerts = {
                "active": [
                    {
                        "sender": "imo",
                        "identifier": "a",
                        "sent": "t",
                        "areas": [{"areaDesc": "Area", **area}],
                    }
                ],
                "upcoming": [],
            }
            matches, unresolved = local_alerts(alerts, origin, {})
            return len(matches), unresolved

        self.assertEqual(result(polygon="64,-21 65,-21 65,-22 64,-21"), (1, 0))
        self.assertEqual(result(polygon="65,-21 66,-21 66,-22 65,-21"), (0, 0))
        self.assertEqual(result(polygon="64,-21 65,-21 65,-22"), (0, 1))
        self.assertEqual(result(polygon="64,-21 65,-21 66,-21 64,-21"), (0, 1))
        self.assertEqual(result(circle=["65,-21 1", "64.05,-21 10"]), (1, 0))
        self.assertEqual(result(circle="64,-21 nan"), (0, 1))
        self.assertEqual(result(circle="64,-21 10", altitude="1000"), (0, 1))
        self.assertEqual(result(geocode=[{"value": "0"}]), (0, 1))

    def test_identity_and_invalid_dates_fail_closed(self):
        good = synthetic()
        for field, value in (
            ("sent", "2026-11-13T12:00:00"),
            ("status", "unexpected"),
            ("msgType", "unexpected"),
            ("msgType", []),
            ("status", {}),
            ("scope", ["Public"]),
        ):
            payload = deepcopy(good)
            payload["alert"][field] = value
            with self.assertRaises(InvalidCap):
                parse_message(payload, identity(good["alert"]))
        with self.assertRaises(InvalidCap):
            parse_message(good, identity(synthetic(ident="different")["alert"]))

    def test_nonpublic_nonactual_and_other_categories_do_not_become_warnings(self):
        for status in ("Test", "Exercise", "Draft", "System"):
            payload = synthetic()
            payload["alert"]["status"] = status
            self.assertFalse(
                parse_message(payload, identity(payload["alert"])).public_actual
            )
        payload = synthetic()
        payload["alert"]["scope"] = "Private"
        self.assertFalse(
            parse_message(payload, identity(payload["alert"])).public_actual
        )
        payload = synthetic()
        for info in payload["alert"]["info"]:
            info["category"] = "Geo"
        self.assertEqual(parse_message(payload, identity(payload["alert"])).infos, ())
