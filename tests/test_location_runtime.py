"""Offline HTTP-to-HA location tests. Movement/failures are synthetic.

Observation rows preserve archived station IDs/times; 1470 forecast rows are
captured. Other forecast locations use explicitly synthetic envelopes/points.
All coordinates are public station coordinates, never private person GPS.
"""

import asyncio
import copy
import json
import tempfile
import unittest
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tests.test_forecast import HA_AVAILABLE, START, payload, synthetic
from tests.test_synop import SHOWERS

if HA_AVAILABLE:
    from aiohttp import ClientSession, web
    from homeassistant import bootstrap, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.data_entry_flow import InvalidData
    from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    from custom_components.vedur_is import station_runtime
    from custom_components.vedur_is.api import CATALOGUE_TTL, ApiError
    from custom_components.vedur_is.config_flow import ConfigFlow
    from custom_components.vedur_is.coordinator import TemperatureCoordinator
    from custom_components.vedur_is.diagnostics import (
        async_get_config_entry_diagnostics,
    )
    from custom_components.vedur_is.directory import SYNOP
    from custom_components.vedur_is.forecast_coordinator import ForecastCoordinator
    from custom_components.vedur_is.location import FORECASTS, OBSERVATIONS
    from custom_components.vedur_is.rain import RAIN as RAIN_PRODUCT
    from custom_components.vedur_is.rain import RAIN_SOURCE
    from custom_components.vedur_is.rain_coordinator import RainCoordinator
    from custom_components.vedur_is.stations import FORECAST_STATIONS, PILOT_STATIONS
    from tests.saved_entries import add_saved_entry

ROOT = Path(__file__).resolve().parents[1]
CATALOGUE = {
    row["station_id"]: {
        "station": row["station_id"],
        "type": row["type"],
        "name": row["name"],
        "owner": row["owner"],
        "lat": row["latitude"],
        "lon": row["longitude"],
    }
    for row in json.loads((ROOT / "research/stations.json").read_text())
    if row["official_active"]
}
BASIC = json.loads((ROOT / "tests/fixtures/basic-observations.json").read_text())
ADMISSION = json.loads((ROOT / "tests/fixtures/station-admission.json").read_text())
RAIN = json.loads(
    (ROOT / "tests/fixtures/forecast-precipitation-evidence.json").read_text()
)["archive"]["wet_ig_1h"]
HOURLY = json.loads((ROOT / "tests/fixtures/official-hourly-rain.json").read_text())


@unittest.skipUnless(HA_AVAILABLE, "Run in pinned HA container")
class LocationRuntimeTests(unittest.IsolatedAsyncioTestCase):
    components_dir = ROOT / "custom_components"

    async def asyncSetUp(self):
        # HTTP pacing has dedicated tests; these fixtures force refreshes.
        pacing = patch("custom_components.vedur_is.api.HOST_REQUEST_SPACING", 0)
        pacing.start()
        self.addCleanup(pacing.stop)
        self.temp = tempfile.TemporaryDirectory()
        Path(self.temp.name, "custom_components").symlink_to(
            self.components_dir, target_is_directory=True
        )
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        self.wall = START
        self.requests = Counter()
        self.catalogue_requests = []
        self.catalogue_rows = copy.deepcopy(CATALOGUE)
        self.catalogue_status = 200
        self.blocks, self.failures = {}, {}
        self.observations = {
            sid: [
                copy.deepcopy(
                    next(
                        e["row"]
                        for e in BASIC["examples"] + ADMISSION["archive"]
                        if e["row"]["station"] == sid
                    )
                )
            ]
            for sid in PILOT_STATIONS
        }
        self.forecasts = {sid: synthetic() for sid in FORECAST_STATIONS}
        self.forecasts[1470] = copy.deepcopy(payload(RAIN["previous"], RAIN["point"]))
        self.metadata = {row["station"]: row for row in BASIC["metadata"]["rows"]}
        self.metadata.update(
            (int(sid), json.loads(item["body"]))
            for sid, item in ADMISSION["probe"]["metadata"].items()
        )
        self.entries = []
        self.synop_rows = [copy.deepcopy(SHOWERS)]
        self.map_stations = {"forecast": set(self.forecasts) | {4380}}
        self.rain_rows = {}
        app = web.Application()
        app.router.add_get("/observations/aws/10min/latest", self.serve_observation)
        app.router.add_get("/forecast", self.serve_forecast)
        app.router.add_get("/stations/{sid}", self.serve_metadata)
        app.router.add_get("/stations", self.serve_catalogue)
        app.router.add_get("/capbroker/active/category/Met", self.serve_cap)
        app.router.add_get("/observations/synop/latest", self.serve_synop)
        app.router.add_get("/map/{kind}/boundary/", self.serve_map)
        app.router.add_get("/observations/aws/hour", self.serve_rain)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Locations test", "country": "IS"}}, self.hass
        )
        self.session = ClientSession()
        obs_init, forecast_init = (
            TemperatureCoordinator.__init__,
            ForecastCoordinator.__init__,
        )
        rain_init = RainCoordinator.__init__

        def init_obs(c, *args):
            obs_init(c, *args)
            c.now = lambda: self.wall.timestamp()
            c.jitter = lambda: 0

        def init_forecast(c, *args):
            forecast_init(c, *args)
            c.now = lambda: self.wall
            c.jitter = lambda: 0

        def init_rain(c, *args):
            rain_init(c, *args)
            c.now = lambda: self.wall.timestamp()
            c.jitter = lambda: 0

        self.patches = [
            patch(
                "custom_components.vedur_is.api.BASE_URL", f"http://127.0.0.1:{port}"
            ),
            patch(
                "custom_components.vedur_is.forecast_api.FORECAST_URL",
                f"http://127.0.0.1:{port}/forecast",
            ),
            patch(
                "custom_components.vedur_is.cap_api.BASE_URL",
                f"http://127.0.0.1:{port}",
            ),
            patch(
                "custom_components.vedur_is.async_get_clientsession",
                return_value=self.session,
            ),
            patch.object(TemperatureCoordinator, "__init__", init_obs),
            patch.object(ForecastCoordinator, "__init__", init_forecast),
            patch.object(RainCoordinator, "__init__", init_rain),
            patch(
                "custom_components.vedur_is.directory.MAP_URL",
                f"http://127.0.0.1:{port}/map",
            ),
        ]
        for p in self.patches:
            p.start()

    async def asyncTearDown(self):
        for event in self.blocks.values():
            event.set()
        await self.hass.async_stop(force=True)
        await self.runner.cleanup()
        await self.session.close()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    async def serve(self, key, body):
        self.requests[key] += 1
        if event := self.blocks.get(key):
            await event.wait()
        return web.json_response(body, status=self.failures.get(key, 200))

    async def serve_observation(self, request):
        if "station_id" not in request.query:
            return await self.serve(
                "overview", [row for rows in self.observations.values() for row in rows]
            )
        sid = int(request.query["station_id"])
        return await self.serve((OBSERVATIONS, sid), self.observations.get(sid, []))

    async def serve_forecast(self, request):
        sid = int(request.query["stationId"])
        return await self.serve(
            (FORECASTS, sid), self.forecasts.get(sid, {"today": [], "nextDays": []})
        )

    async def serve_metadata(self, request):
        sid = int(request.match_info["sid"])
        return await self.serve(("metadata", sid), self.metadata[sid])

    async def serve_catalogue(self, request):
        self.catalogue_requests.append(dict(request.query))
        return web.json_response(
            list(self.catalogue_rows.values()), status=self.catalogue_status
        )

    async def serve_cap(self, _request):
        self.requests[("cap", "Met")] += 1
        return web.Response(status=204)

    async def serve_synop(self, request):
        sid = int(request.query["station_id"])
        return await self.serve((SYNOP, sid), self.synop_rows)

    async def serve_map(self, request):
        kind = request.match_info["kind"]
        return await self.serve(
            ("map", kind),
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "geometry": {
                            "type": "Point",
                            "coordinates": [row["lon"], row["lat"]],
                        },
                        "properties": {
                            "station": {
                                "id": sid,
                                "name": row["name"],
                                "isVirtual": False,
                            },
                            kind: {},
                        },
                    }
                    for sid in sorted(self.map_stations[kind])
                    if (row := self.catalogue_rows.get(sid))
                ],
            },
        )

    async def serve_rain(self, request):
        sid = int(request.query["station_id"])
        return await self.serve(("rain", sid), self.rain_rows.get(sid, []))

    async def start_public_flow(self, step):
        menu = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        return await self.hass.config_entries.flow.async_configure(
            menu["flow_id"], {"next_step_id": step}
        )

    async def add_locations(self, entry, step, fields):
        manager = self.hass.config_entries.subentries
        menu = await manager.async_init(
            (entry.entry_id, "location"), context={"source": "user"}
        )
        form = await manager.async_configure(menu["flow_id"], {"next_step_id": step})
        result = await manager.async_configure(form["flow_id"], fields)
        await self.settle()
        return result

    def location_entries(self, entry):
        return {location.unique_id: location for location in entry.subentries.values()}

    def location_entities(self, entry, location):
        return [
            entity
            for entity in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
            if entity.config_subentry_id == location.subentry_id
        ]

    async def test_home_and_people_setup_creates_existing_people_without_duplicates(
        self,
    ):
        self.put("zone.home", state="0")
        self.put("person.first", friendly_name="First")
        self.put("person.second", 3470, friendly_name="Second")
        await self.setup_place("place_location", source_entity_id="person.first")
        form = await self.start_public_flow("home_people")
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {}
        )
        self.assertEqual(result["type"], "create_entry")
        group = result["result"]
        self.entries.append(group)
        await self.settle()
        self.assertEqual(
            {
                subentry.data["source_entity_id"]
                for subentry in group.subentries.values()
            },
            {"zone.home", "person.second"},
        )
        self.assertEqual(len(self.hass.config_entries.async_entries("vedur_is")), 2)
        duplicate = await self.add_locations(group, "home_people", {})
        self.assertEqual(duplicate["reason"], "already_configured")

    async def test_bulk_setup_creates_one_service_and_keeps_stations_independent(
        self,
    ):
        form = await self.start_public_flow("place_station")
        selector = next(iter(form["data_schema"].schema.values()))
        label = next(
            option["label"]
            for option in selector.config["options"]
            if option["value"] == "1474"
        )
        self.assertIn(CATALOGUE[1474]["owner"], label)
        self.assertIn("Observations + Forecast", label)
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"station_ids": ["1474", "31475", "4380", "3471", "3229"]}
        )
        self.assertEqual(result["type"], "create_entry")
        group = result["result"]
        self.entries.append(group)
        await self.settle()
        self.assertEqual(self.hass.config_entries.async_entries("vedur_is"), [group])
        self.assertEqual(
            {subentry.data["station_id"] for subentry in group.subentries.values()},
            {1474, 31475, 4380, 3471, 3229},
        )
        devices = dr.async_entries_for_config_entry(
            dr.async_get(self.hass), group.entry_id
        )
        self.assertEqual(len(devices), 5)
        self.assertIn("Weather station - Observations only", {d.model for d in devices})
        self.assertIn("Weather station - Observations + Forecast", {d.model for d in devices})
        self.assertTrue(all(device.area_id is None for device in devices))
        owners = {
            id_: device.manufacturer
            for device in devices
            for _, id_ in device.identifiers
        }
        for sid in (1474, 31475):
            self.assertEqual(owners[f"location_station_{sid}"], CATALOGUE[sid]["owner"])
        self.assertTrue(
            all(
                self.location_entities(group, location)
                for location in group.subentries.values()
            )
        )
        places = self.location_entries(group)
        remove = places["place_station_31475"]
        other = places["place_station_1474"]
        untouched = group.runtime_data.locations[other.subentry_id]
        weather = next(
            e for e in self.location_entities(group, other) if e.domain == "weather"
        )
        removed_entities = self.location_entities(group, remove)
        self.hass.config_entries.async_remove_subentry(group, remove.subentry_id)
        await self.settle()
        self.assertNotIn(remove.subentry_id, group.runtime_data.locations)
        self.assertIs(group.runtime_data.locations[other.subentry_id], untouched)
        self.assertEqual(
            self.hass.states.get(weather.entity_id).attributes["temperature"], 8.9
        )
        self.assertTrue(
            all(self.hass.states.get(e.entity_id) is None for e in removed_entities)
        )
        self.assertEqual(
            len(
                dr.async_entries_for_config_entry(
                    dr.async_get(self.hass), group.entry_id
                )
            ),
            4,
        )

        more = await self.add_locations(
            group, "place_station", {"station_ids": ["1474", "3470", "31475"]}
        )
        self.assertEqual(more["type"], "create_entry")
        self.assertEqual(more["title"], CATALOGUE[3470]["name"])
        self.assertEqual(more["description"], "additional_locations")
        self.assertEqual(more["description_placeholders"]["locations"], CATALOGUE[31475]["name"])
        self.assertEqual(
            {subentry.data["station_id"] for subentry in group.subentries.values()},
            {1474, 31475, 4380, 3471, 3229, 3470},
        )
        self.assertIs(group.runtime_data.locations[other.subentry_id], untouched)

    async def test_retarget_changes_display_name_but_preserves_ids(self):
        self.put("zone.home", state="0")
        self.put("person.alice", friendly_name="Alice")
        form = await self.start_public_flow("home_people")
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {}
        )
        group = result["result"]
        self.entries.append(group)
        await self.settle()
        self.put("person.bob", 3470, friendly_name="Bob")
        person = self.location_entries(group)["location_pilot_person.alice"]
        weather = next(
            e for e in self.location_entities(group, person) if e.domain == "weather"
        )
        manager = self.hass.config_entries.subentries
        form = await manager.async_init(
            (group.entry_id, "location"),
            context={"source": "reconfigure", "subentry_id": person.subentry_id},
        )
        choices = await manager.async_configure(
            form["flow_id"], {"source_entity_id": "person.bob", "manual": True}
        )
        self.assertEqual(choices["step_id"], "choose_stations")
        options = next(iter(choices["data_schema"].schema.values())).config["options"]
        self.assertIn(
            "0.0 km", next(o["label"] for o in options if o["value"] == "3470")
        )
        await manager.async_configure(form["flow_id"], {"observation_override": "3470"})
        await self.settle()
        self.assertEqual(person.title, "Bob")
        self.assertEqual(
            dr.async_get(self.hass).async_get(weather.device_id).name, "Bob"
        )
        state = self.hass.states.get(weather.entity_id)
        self.assertEqual(state.attributes["friendly_name"], "Bob")
        self.assertEqual(state.attributes["observation_station_id"], 3470)
        self.put("person.bob", 3470, restored=True)
        await self.settle()
        self.assertEqual(self.hass.states.get(weather.entity_id).state, "unavailable")

    async def test_combined_site_does_not_duplicate_after_inventory_recovers(self):
        self.map_stations["forecast"].discard(1470)
        form = await self.start_public_flow("place_station")
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"station_ids": ["1470"]}
        )
        group = result["result"]
        self.entries.append(group)
        await self.settle()
        menu = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertNotIn("place_station", menu["menu_options"])
        self.assertIn("alerts", menu["menu_options"])
        self.map_stations["forecast"].add(1)
        station_runtime(self.hass).directory._forecast_map = (0, {}, None)
        await next(iter(group.runtime_data.locations.values()))._refresh_directory()
        result = await self.add_locations(
            group, "place_station", {"station_ids": ["1"]}
        )
        self.assertEqual(result["reason"], "already_configured")
        self.assertEqual(len(group.subentries), 1)

    async def test_group_reconfigure_keeps_devices_and_other_locations_running(self):
        self.put("zone.home", state="0")
        self.put("person.first", friendly_name="First")
        form = await self.start_public_flow("home_people")
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {}
        )
        group = result["result"]
        self.entries.append(group)
        await self.settle()
        places = self.location_entries(group)
        home = places["location_pilot_zone.home"]
        person = places["location_pilot_person.first"]
        before = group.runtime_data.locations[person.subentry_id]
        ids = {e.entity_id for e in self.location_entities(group, home)}

        manager = self.hass.config_entries.subentries
        flow = await manager.async_init(
            (group.entry_id, "location"),
            context={"source": "reconfigure", "subentry_id": home.subentry_id},
        )
        changed = await manager.async_configure(
            flow["flow_id"], {"observation_override": "31475"}
        )
        self.assertEqual(changed["reason"], "reconfigure_successful")
        await self.settle()
        self.assertIs(group.runtime_data.locations[person.subentry_id], before)
        self.assertEqual(home.data["observation_override"], 31475)
        self.assertEqual(
            {e.entity_id for e in self.location_entities(group, home)}, ids
        )

        self.assertTrue(await self.hass.config_entries.async_reload(group.entry_id))
        await self.settle()
        self.assertEqual(
            {e.entity_id for e in self.location_entities(group, home)}, ids
        )

    async def test_picker_uses_one_overview_and_keeps_report_gaps_distinct(self):
        self.observations[1474] = [
            {"station": 1474, "time": START.isoformat(), "t": 0, "f": 0}
        ]
        self.observations[31475] = [
            {"station": 31475, "time": START.isoformat(), "t": None}
        ]
        self.observations[3470] = []
        with patch(
            "custom_components.vedur_is.directory.time", return_value=START.timestamp()
        ):
            form = await self.start_public_flow("place_station")
            self.put("zone.home", state="0")
            manual = await self.start_public_flow("place_location")
            choices = await self.hass.config_entries.flow.async_configure(
                manual["flow_id"], {"source_entity_id": "zone.home", "manual": True}
            )
        for step in (form, choices):
            selector = next(iter(step["data_schema"].schema.values()))
            labels = {o["value"]: o["label"] for o in selector.config["options"]}
            self.assertIn("Temp, Wind", labels["1474"])
            self.assertIn("No main readings", labels["31475"])
            self.assertIn("No recent report", labels["3470"])
        self.assertEqual(self.requests["overview"], 1)
        self.assertFalse(self.requests[OBSERVATIONS, 1474])

    async def test_overview_failure_does_not_block_station_setup(self):
        self.failures["overview"] = 503
        form = await self.start_public_flow("place_station")
        selector = next(iter(form["data_schema"].schema.values()))
        self.assertTrue(
            any(
                "Readings not checked" in o["label"] for o in selector.config["options"]
            )
        )

    async def test_native_map_opens_distance_sorted_station_checklist(self):
        form = await self.start_public_flow("pick_on_map")
        result = await self.hass.config_entries.flow.async_configure(
            form["flow_id"], {"point": {"latitude": 63.6922, "longitude": -19.4368}}
        )
        self.assertEqual(result["step_id"], "place_station")
        item, selector = next(iter(result["data_schema"].schema.items()))
        self.assertEqual(item.default(), [])
        options = selector.config["options"]
        self.assertEqual(selector.config["mode"], "list")
        distances = [float(o["label"].split()[0]) for o in options]
        self.assertEqual(distances, sorted(distances))
        self.assertLessEqual(len(options), 12)

    async def test_one_off_forecast_snaps_and_shares_station_without_adding_entry(self):
        chart = self.forecasts[4380] = synthetic()
        chart["nextDays"] = [
            {**chart["today"][-1], "time": (START + timedelta(hours=hour)).isoformat()}
            for hour in (11, 17)
        ]
        await self.setup_place("place_station", station_id="4380")
        lat, lon = CATALOGUE[4380]["lat"], CATALOGUE[4380]["lon"]
        result = await self.hass.services.async_call(
            "vedur_is",
            "get_forecast_for_location",
            {"latitude": lat, "longitude": lon},
            blocking=True,
            return_response=True,
        )
        self.assertEqual(result["forecast_station"]["station_id"], 4380)
        self.assertEqual(result["forecast_station"]["distance_km"], 0)
        forecast = result["forecast"]
        self.assertEqual(len(forecast), 10)
        self.assertEqual(
            [point["datetime"] for point in forecast[-2:]],
            [point["time"] for point in chart["nextDays"]],
        )
        self.assertTrue(all("precipitation" not in point for point in forecast[-2:]))
        self.assertEqual(result["units"]["wind_speed"], "m/s")
        self.assertEqual(self.requests[FORECASTS, 4380], 1)
        self.assertEqual(len(self.hass.config_entries.async_entries("vedur_is")), 1)

    async def test_one_off_forecast_raises_when_no_forecast_is_usable(self):
        await self.setup_place("place_station", station_id="1474")

        async def get_forecast(station_id):
            row = CATALOGUE[station_id]
            return await self.hass.services.async_call(
                "vedur_is",
                "get_forecast_for_location",
                {"latitude": row["lat"], "longitude": row["lon"]},
                blocking=True,
                return_response=True,
            )

        for station_id, status in ((4380, 503), (3470, 200)):
            self.failures[(FORECASTS, station_id)] = status
            self.forecasts[station_id] = {"today": [], "nextDays": []}
            with self.subTest(status=status):
                with self.assertRaises(HomeAssistantError) as raised:
                    await get_forecast(station_id)
                self.assertNotIsInstance(raised.exception, ServiceValidationError)
                self.assertEqual(
                    raised.exception.translation_key, "forecast_unavailable"
                )
                self.assertEqual(
                    raised.exception.translation_placeholders,
                    {"station": CATALOGUE[station_id]["name"]},
                )
                # The failed action must not leave its station polling.
                self.assertNotIn(
                    (FORECASTS, station_id), station_runtime(self.hass)._slots
                )

        directory = station_runtime(self.hass).directory
        directory._forecast_map = (0, {}, None)
        self.failures[("map", "forecast")] = 503
        with self.assertRaises(HomeAssistantError) as raised:
            await get_forecast(4380)
        self.assertNotIsInstance(raised.exception, ServiceValidationError)
        self.assertEqual(
            raised.exception.translation_key, "forecast_directory_unavailable"
        )

    async def test_moving_rain_shares_measured_interval_and_drops_old_instrument_on_move(
        self,
    ):
        wet = HOURLY["wet"]
        self.wall = datetime.fromisoformat(wet["time"] + "+00:00") + timedelta(
            minutes=21
        )
        self.rain_rows[1474] = [wet]
        self.observations[1474][0]["time"] = (
            self.wall - timedelta(minutes=5)
        ).isoformat()
        self.put("zone.home", state="0")
        self.put("device_tracker.route")
        home = await self.setup_place("place_location", source_entity_id="zone.home")
        route = await self.setup_place(
            "place_location", source_entity_id="device_tracker.route"
        )
        before = self.entity(route, RAIN_PRODUCT)
        self.assertEqual(float(before.state), wet["r"])
        self.assertEqual(before.attributes["measurement_station_id"], 1474)
        self.assertEqual(before.attributes["period_end"], wet["time"] + "+00:00")
        self.assertEqual(self.requests["rain", 1474], 1)
        self.put("device_tracker.route", 3470)
        await self.settle()
        self.assertEqual(self.hass.states.get(before.entity_id).state, "unavailable")
        self.assertEqual(float(self.entity(home, RAIN_PRODUCT).state), wet["r"])

    async def test_rain_discovered_directly_without_a_map_marker(self):
        sid = 31475
        self.map_stations["forecast"].discard(sid)
        wet = HOURLY["wet"]
        self.wall = datetime.fromisoformat(wet["time"] + "+00:00") + timedelta(
            minutes=21
        )
        self.observations[sid][0]["time"] = self.wall.isoformat()
        # A valid batch for the wrong physical instrument is not safe for a direct lookup.
        self.rain_rows[sid] = [wet]
        fixed = await self.setup_place("place_station", station_id=str(sid))
        self.put("zone.home", sid, state="0")
        moving = await self.setup_place(
            "place_location",
            source_entity_id="zone.home",
            observation_override=str(sid),
        )
        for entry in (fixed, moving):
            self.assertEqual(
                entry.runtime_data.rain_attributes()["latest_result"], "wrong_station"
            )
            self.assertIsNone(entry.runtime_data.coordinator(RAIN_PRODUCT))
        self.assertEqual(self.requests["rain", sid], 1)
        self.wall += timedelta(hours=1)
        next_time = self.wall.replace(minute=0).isoformat()
        self.rain_rows[sid] = [dict(wet, station=sid, time=next_time)]
        await self.refresh(fixed, RAIN_PRODUCT, sid)
        for entry in (fixed, moving):
            rain = self.entity(entry, RAIN_PRODUCT)
            self.assertEqual(float(rain.state), wet["r"])
            self.assertEqual(rain.attributes["measurement_station_id"], sid)
        self.assertEqual(self.requests["rain", sid], 2)

    async def test_quiet_clock_ticks_still_publish_new_timestamps_and_expiry(self):
        sid = 1474
        row = self.observations[sid][0]
        row.update(time=self.wall.isoformat(), t=8)
        entry = await self.setup_place("place_station", station_id=str(sid))
        runtime = entry.runtime_data
        obs = runtime._leases[OBSERVATIONS, sid].coordinator
        rain = runtime._leases[RAIN_PRODUCT, sid].coordinator
        notifications = []
        self.addCleanup(runtime.subscribe(lambda: notifications.append(self.wall)))
        self.wall += timedelta(seconds=30)
        obs._clock_changed(None)
        rain._clock_changed(None)
        self.assertEqual(notifications, [])

        self.wall += timedelta(minutes=9, seconds=30)
        row["time"] = self.wall.isoformat()
        await self.refresh(entry, OBSERVATIONS, sid)
        self.assertEqual(notifications, [self.wall])
        sensor = self.temperature(entry)
        self.assertEqual(float(sensor.state), 8)
        self.assertEqual(sensor.attributes["observation_time"], row["time"])

        self.wall += timedelta(minutes=20)
        obs._clock_changed(None)
        self.assertEqual(self.temperature(entry).attributes["data_status"], "retained")
        obs._clock_changed(None)
        self.assertEqual(len(notifications), 2)
        self.wall += timedelta(minutes=10)
        obs._clock_changed(None)
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.assertEqual(len(notifications), 3)

    async def test_hourly_observation_learns_expiry_without_changing_measured_time(
        self,
    ):
        sid = 1474
        self.wall = self.wall.replace(minute=5, second=0, microsecond=0)
        stamp = self.wall.replace(minute=0)
        self.observations[sid][0]["time"] = stamp.isoformat()
        entry = await self.setup_place("place_station", station_id=str(sid))
        c = entry.runtime_data._leases[OBSERVATIONS, sid].coordinator
        c.monotonic = lambda: (self.wall - stamp).total_seconds()
        for minute in range(10, 186, 5):
            self.wall = stamp + timedelta(minutes=minute)
            self.observations[sid][0]["time"] = self.wall.replace(minute=0).isoformat()
            await self.refresh(entry, OBSERVATIONS, sid)
        report = stamp + timedelta(hours=3)
        self.wall = report + timedelta(minutes=58)
        c._clock_changed(None)
        sensor = self.temperature(entry)
        self.assertEqual(sensor.attributes["data_status"], "retained")
        self.assertEqual(sensor.attributes["station_reporting_interval_seconds"], 3600)
        self.assertEqual(sensor.attributes["observation_time"], report.isoformat())
        self.wall = report + timedelta(minutes=70)
        c._clock_changed(None)
        self.assertEqual(self.temperature(entry).state, "unavailable")

    async def test_saved_station_gets_catalogue_owner_after_refresh(self):
        entry = await self.setup_place("place_station", station_id="1474")
        registry = dr.async_get(self.hass)
        (device,) = dr.async_entries_for_config_entry(registry, entry.entry_id)
        registry.async_update_device(device.id, manufacturer=None)
        api = entry.runtime_data.pool.observation_api
        api.station_owners.clear()
        api._catalogue_due = 0
        await entry.runtime_data._refresh_directory()
        self.assertEqual(
            registry.async_get(device.id).manufacturer, CATALOGUE[1474]["owner"]
        )
        self.assertEqual(
            self.temperature(entry).attributes["station_owner"],
            CATALOGUE[1474]["owner"],
        )

    async def test_group_diagnoses_incomplete_hour_through_reload_and_retry(self):
        wet = HOURLY["wet"]
        end = datetime.fromisoformat(wet["time"] + "+00:00")
        self.wall = end + timedelta(minutes=21)
        self.rain_rows[1474] = [dict(wet, count_measurements=5)]
        self.observations[1474][0]["time"] = self.wall.isoformat()
        self.put("zone.home", state="0")
        self.put("person.private")
        form = await self.start_public_flow("home_people")
        with self.assertLogs(RainCoordinator.__module__, "DEBUG") as first:
            result = await self.hass.config_entries.flow.async_configure(
                form["flow_id"], {}
            )
            group = result["result"]
            self.entries.append(group)
            await self.settle()
        self.assertIn("missing_field", "\n".join(first.output))
        self.assertEqual(self.requests["rain", 1474], 1)

        def states(is_weather):
            return [
                self.hass.states.get(e.entity_id)
                for e in er.async_entries_for_config_entry(
                    er.async_get(self.hass), group.entry_id
                )
                if (
                    e.domain == "weather"
                    if is_weather
                    else e.unique_id.endswith(RAIN_PRODUCT)
                )
            ]

        rain = states(False)
        self.assertEqual(len(rain), 2)
        self.assertTrue(all(s.state == "unavailable" for s in rain))
        for weather in states(True):
            self.assertEqual(
                weather.attributes["hourly_precipitation_details"]["latest_result"],
                "missing_field",
            )
        diagnostic = await async_get_config_entry_diagnostics(self.hass, group)
        self.assertEqual(len(diagnostic["locations"]), 2)
        for location in diagnostic["locations"]:
            details = location["hourly_precipitation"]
            self.assertIn(RAIN_SOURCE, location["sources"])
            self.assertEqual(details["source_product"], RAIN_SOURCE)
            self.assertEqual(details["data_status"], "missing")
            self.assertEqual(details["requested_period_end"], end.isoformat())
            self.assertEqual(details["last_attempt"], self.wall)
        serialized = json.dumps(diagnostic, default=str)
        for private in (
            "person.private",
            "zone.home",
            "latitude",
            "longitude",
            "distance_km",
        ):
            self.assertNotIn(private, serialized)

        self.assertTrue(await self.hass.config_entries.async_reload(group.entry_id))
        await self.settle()
        self.assertEqual(self.requests["rain", 1474], 1)
        self.assertTrue(all(s.state == "unavailable" for s in states(False)))

        self.wall = end + timedelta(minutes=35)
        self.rain_rows[1474] = [wet]
        runtime = next(iter(group.runtime_data.locations.values()))
        coordinator = runtime._leases[RAIN_PRODUCT, 1474].coordinator
        coordinator.gate.next_allowed = 0
        with self.assertLogs(RainCoordinator.__module__, "DEBUG") as retry:
            await coordinator.async_refresh()
        self.assertIn("value (instrument 1474)", "\n".join(retry.output))
        self.assertEqual(self.requests["rain", 1474], 2)
        for sensor in states(False):
            self.assertEqual(float(sensor.state), wet["r"])
            self.assertEqual(sensor.attributes["period_end"], end.isoformat())

    async def test_forecast_condition_is_labelled(self):
        self.put("zone.home", state="0")
        self.forecasts[1474] = synthetic()
        home = await self.setup_place("place_location", source_entity_id="zone.home")
        fixed = await self.setup_place("place_station", station_id="1474")
        condition = self.entity(home, FORECASTS)
        self.assertIn("forecast_time", condition.attributes)
        self.assertEqual(condition.attributes["source_product"], "vedur_is_forecast")
        for entry in (home, fixed):
            weather = self.entity(entry, f"{FORECASTS}_hourly")
            self.assertEqual(weather.state, "rainy")
            self.assertEqual(
                weather.attributes["condition_source"], "vedur_is_forecast"
            )
            self.assertEqual(weather.attributes["condition_station_id"], 1474)
            self.assertEqual(
                weather.attributes["observation_station_owner"],
                CATALOGUE[1474]["owner"],
            )
            self.assertEqual(
                weather.attributes["forecast_station_owner"], CATALOGUE[1474]["owner"]
            )
            self.assertEqual(
                weather.attributes["observation_field_statuses"]["temperature"],
                "current",
            )

    async def test_location_measurements_keep_statistics_classes(self):
        self.forecasts[1474] = synthetic()
        entries = []
        for source in ("zone.home", "person.traveller", "device_tracker.route"):
            self.put(source, state="0" if source == "zone.home" else "not_home")
            entries.append(
                await self.setup_place("place_location", source_entity_id=source)
            )
        entries.append(await self.setup_place("place_station", station_id="1474"))
        for entry in entries:
            with self.subTest(location=entry.title):
                for field in (
                    "temperature",
                    "humidity",
                    "dew_point",
                    "wind_speed",
                    "wind_gust",
                    "sea_level_pressure",
                ):
                    self.assertEqual(
                        self.entity(entry, f"{OBSERVATIONS}_{field}").attributes[
                            "state_class"
                        ],
                        "measurement",
                    )
                self.assertEqual(
                    self.entity(entry, f"{OBSERVATIONS}_wind_direction").attributes[
                        "state_class"
                    ],
                    "measurement_angle",
                )
                self.assertNotIn(
                    "state_class", self.entity(entry, RAIN_PRODUCT).attributes
                )
                self.assertNotIn(
                    "state_class", self.entity(entry, FORECASTS).attributes
                )

    async def setup_place(self, step, **fields):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertNotIn("temperature", flow["menu_options"])
        await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"next_step_id": step}
        )
        if "station_id" in fields:
            fields["station_ids"] = [fields.pop("station_id")]

        async def standalone(flow, places):
            # Exercise the previous build's saved configuration without a migration.
            [(uid, title, data)] = places
            await flow.async_set_unique_id(uid)
            flow._abort_if_unique_id_configured()
            return flow.async_create_entry(title=title, data=data)

        if step == "place_location" and "observation_override" in fields:
            await self.hass.config_entries.flow.async_configure(
                flow["flow_id"],
                {"source_entity_id": fields.pop("source_entity_id"), "manual": True},
            )
        with patch.object(ConfigFlow, "_finish_places", standalone):
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], fields
            )
        self.assertEqual(result["type"], "create_entry", result)
        entry = result["result"]
        self.entries.append(entry)
        await self.settle()
        return entry

    async def test_place_exposes_observations_and_forecast_with_independent_sources(
        self,
    ):
        self.put("zone.home", state="0")
        self.forecasts[1474] = synthetic()
        entry = await self.setup_place("place_location", source_entity_id="zone.home")
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.state, "rainy")
        self.assertEqual(weather.attributes["temperature"], 8.9)
        self.assertEqual(weather.attributes["observation_station_id"], 1474)
        self.assertEqual(weather.attributes["forecast_station_id"], 1474)
        self.assertEqual(
            weather.attributes["observation_time"],
            self.observations[1474][0]["time"] + "+00:00",
        )
        self.assertTrue(await self.get_forecasts(entry))
        self.assertEqual(self.requests[("map", "forecast")], 1)
        self.assertEqual(self.requests[("map", "observation")], 0)
        self.assertEqual(len(self.catalogue_requests), 1)
        registry = er.async_entries_for_config_entry(
            er.async_get(self.hass), entry.entry_id
        )
        self.assertEqual(sum(item.disabled for item in registry), 2)

    async def test_place_moving_and_fixed_share_newly_discovered_forecast(self):
        self.forecasts[4380] = synthetic()
        self.put("device_tracker.route", 4380)
        moving = await self.setup_place(
            "place_location", source_entity_id="device_tracker.route"
        )
        fixed = await self.setup_place("place_station", station_id="4380")
        self.assertEqual(self.requests[(FORECASTS, 4380)], 1)
        self.assertEqual(self.requests[("map", "forecast")], 1)
        self.assertEqual(self.requests[(OBSERVATIONS, 4380)], 1)
        self.assertEqual(moving.runtime_data.coordinator(FORECASTS).station_id, 4380)
        self.assertEqual(fixed.runtime_data.coordinator(FORECASTS).station_id, 4380)
        self.assertEqual(fixed.runtime_data.coordinator(OBSERVATIONS).station_id, 4380)

    async def test_place_forecast_inventory_outage_does_not_block_observations(self):
        self.put("zone.home", state="0")
        self.failures[("map", "forecast")] = 503
        entry = await self.setup_place("place_location", source_entity_id="zone.home")
        eid = self.entity(entry, f"{FORECASTS}_hourly").entity_id
        self.assertEqual(self.hass.states.get(eid).attributes["temperature"], 8.9)
        self.assertIsNone(self.hass.states.get(eid).attributes["forecast_station_id"])
        self.assertEqual(self.requests[("map", "forecast")], 1)
        self.failures.clear()
        entry.runtime_data.pool.directory._forecast_map = (0, {}, None)
        await entry.runtime_data._refresh_directory()
        await self.settle()
        self.assertTrue(await self.get_forecasts(entry))

    async def test_user_menu_offers_only_places_and_alerts(self):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "user"}
        )
        self.assertEqual(
            set(flow["menu_options"]),
            {
                "home_people",
                "place_location",
                "place_station",
                "pick_on_map",
                "alerts",
            },
        )
        with self.assertRaises(InvalidData):
            await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {"next_step_id": "feeds"}
            )

    async def test_fixed_product_survives_map_omission_and_starts_offline_from_inventory(
        self,
    ):
        sid = 4380
        self.forecasts[sid] = synthetic()
        entry = await self.setup_place("place_station", station_id=str(sid))
        runtime = entry.runtime_data
        saved = dict(entry.data["products"])
        forecast = runtime.coordinator(FORECASTS)
        self.assertIsNotNone(forecast)
        self.map_stations["forecast"].remove(sid)
        runtime.pool.directory._forecast_map = (0, {}, None)
        await runtime._refresh_directory()
        await self.settle()
        self.assertIs(runtime.coordinator(FORECASTS), forecast)
        self.assertEqual(entry.data["products"], saved)

        await self.hass.config_entries.async_unload(entry.entry_id)
        # No cached values or request gates: the direct endpoint must be queried.
        pool = runtime.pool
        pool._forecast_caches.clear()
        pool._gates.clear()
        pool.directory._forecast_map = (0, {}, None)
        pool.observation_api._catalogue_due = 0
        self.catalogue_status = 503
        self.failures[("map", "forecast")] = 503
        self.assertTrue(await self.hass.config_entries.async_setup(entry.entry_id))
        await self.settle()
        self.assertEqual(self.requests[FORECASTS, sid], 2)
        self.assertEqual(entry.runtime_data.coordinator(FORECASTS).station_id, sid)
        self.assertEqual(entry.data["products"], saved)

    async def test_place_prefers_usable_temperature_without_mixing_stations(self):
        self.put("zone.home", state="0")
        self.observations[1474][0].update(t=None, rh=80)
        self.observations[31475][0].update(t=7.5, rh=60)
        entry = await self.setup_place("place_location", source_entity_id="zone.home")
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.attributes["observation_station_id"], 31475)
        self.assertEqual(weather.attributes["temperature"], 7.5)
        self.assertEqual(weather.attributes["humidity"], 60)

        # If no eligible station has temperature, preserve other nearby values.
        self.wall += timedelta(minutes=5)
        self.observations[31475][0].update(t=None, time=self.wall.isoformat())
        await self.refresh(entry, OBSERVATIONS, 31475)
        self.wall += timedelta(minutes=25)
        self.observations[1474][0].update(time=self.wall.isoformat())
        await self.refresh(entry, OBSERVATIONS, 1474)
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.attributes["observation_station_id"], 1474)
        self.assertNotIn("temperature", weather.attributes)
        self.assertEqual(weather.attributes["humidity"], 80)

    async def test_fixed_directory_can_add_a_product_without_replacing_bindings(self):
        sid = 4380
        self.map_stations["forecast"].remove(sid)
        entry = await self.setup_place("place_station", station_id=str(sid))
        runtime = entry.runtime_data
        self.assertNotIn(FORECASTS, entry.data["products"])
        self.assertEqual(
            self.entity(entry, f"{FORECASTS}_hourly").attributes["supported_features"],
            0,
        )
        previous = runtime.coordinator(OBSERVATIONS)

        self.map_stations["forecast"].add(sid)
        self.forecasts[sid] = synthetic()
        runtime.pool.directory._forecast_map = (0, {}, None)
        await runtime._refresh_directory()
        await self.settle()

        self.assertIs(runtime.coordinator(OBSERVATIONS), previous)
        self.assertEqual(entry.data["products"][FORECASTS][0], sid)
        self.assertEqual(runtime.coordinator(FORECASTS).station_id, sid)
        self.assertNotEqual(
            self.entity(entry, f"{FORECASTS}_hourly").attributes["supported_features"],
            0,
        )

    async def reconfigure_place(self, entry, **fields):
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], fields
        )
        await self.settle()
        return result

    async def test_retarget_preserves_entity_ids_and_allows_readding_original(self):
        original, replacement = "device_tracker.route", "device_tracker.renamed"
        self.put(original, friendly_name="Route")
        self.put(replacement, 3470, friendly_name="Renamed route")
        entry = await self.setup_place("place_location", source_entity_id=original)
        registry = er.async_get(self.hass)

        def entity_ids(item):
            return {
                (e.unique_id, e.entity_id)
                for e in er.async_entries_for_config_entry(registry, item.entry_id)
            }

        ids = entity_ids(entry)
        runtime = entry.runtime_data
        self.hass.states.async_remove(original)
        await self.settle()
        result = await self.reconfigure_place(entry, source_entity_id=replacement)
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.assertIs(entry.runtime_data, runtime)
        self.assertEqual(entity_ids(entry), ids)
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.attributes["source_entity_id"], replacement)
        self.assertEqual(weather.attributes["observation_station_id"], 3470)
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.settle()
        self.assertEqual(entity_ids(entry), ids)
        self.put(original, friendly_name="Other route")
        other = await self.setup_place("place_location", source_entity_id=original)
        self.assertTrue(entity_ids(other).isdisjoint(ids))
        duplicate = await self.reconfigure_place(entry, source_entity_id=original)
        self.assertEqual(duplicate["reason"], "already_configured")
        self.assertEqual(entry.data["source_entity_id"], replacement)

    async def test_override_distance_is_validated_for_new_location_choices(self):
        self.put("zone.home", state="0")
        entry = await self.setup_place("place_location", source_entity_id="zone.home")
        result = await self.reconfigure_place(
            entry, observation_override="3470", forecast_override="3470"
        )
        self.assertEqual(result["type"], "form")
        self.assertEqual(
            result["errors"],
            {
                "observation_override": "station_out_of_range",
                "forecast_override": "station_out_of_range",
            },
        )
        self.assertIsNone(entry.data["observation_override"])
        self.assertIsNone(entry.data["forecast_override"])

    async def test_fixed_reykjavik_routes_forecast_and_rain_independently(self):
        self.map_stations["forecast"].discard(1470)
        self.map_stations["forecast"].add(1)
        example = HOURLY["reykjavik"]
        self.wall = datetime.fromisoformat(example["time"] + "+00:00") + timedelta(
            minutes=20
        )
        self.rain_rows[1470] = [example]
        entry = await self.setup_place("place_station", station_id="1")
        # Reload a saved RC7 entry that used the website route for rain.
        products = {
            **entry.data["products"],
            RAIN_PRODUCT: entry.data["products"][FORECASTS],
        }
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, "products": products}
        )
        self.assertTrue(await self.hass.config_entries.async_reload(entry.entry_id))
        await self.settle()
        registry = er.async_entries_for_config_entry(
            er.async_get(self.hass), entry.entry_id
        )
        rain = next(
            self.hass.states.get(item.entity_id)
            for item in registry
            if item.entity_id.endswith("_hourly_precipitation")
        )
        self.assertEqual(float(rain.state), example["r"])
        self.assertEqual(rain.attributes["station_id"], 1470)
        self.assertEqual(rain.attributes["measurement_station_id"], 1470)
        self.assertEqual(self.requests[(OBSERVATIONS, 1470)], 1)
        self.assertFalse(self.requests[(OBSERVATIONS, 1)])
        self.assertEqual(self.requests[(FORECASTS, 1)], 1)
        self.assertEqual(self.requests[("rain", 1470)], 1)
        self.assertFalse(self.requests[("rain", 1)])

    async def test_combined_site_has_searchable_ids_and_uses_forecast_condition(self):
        self.map_stations["forecast"].discard(1470)
        self.map_stations["forecast"].add(1)
        report_time = datetime.fromisoformat(SHOWERS["time"] + "+00:00")
        self.wall = report_time + timedelta(minutes=5)
        self.observations[1470][0]["time"] = self.wall.isoformat()
        self.forecasts[1] = payload(
            *[
                {
                    **row,
                    "time": (report_time + timedelta(hours=hour)).isoformat(),
                    "icon": "Overcast",
                }
                for hour, row in enumerate(synthetic(hours=2)["today"])
            ]
        )
        form = await self.start_public_flow("place_station")
        selector = next(iter(form["data_schema"].schema.values()))
        labels = {
            option["value"]: option["label"] for option in selector.config["options"]
        }
        self.assertIn("Reykjavík (1 / 1470)", labels["1"])
        self.assertNotIn("1470", labels)
        entry = await self.setup_place("place_station", station_id="1")
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.state, "cloudy")
        self.assertEqual(weather.attributes["condition_source"], "vedur_is_forecast")
        self.assertEqual(weather.attributes["condition_station_id"], 1)
        self.assertNotIn("condition_observation_time", weather.attributes)
        self.assertEqual(self.requests[FORECASTS, 1], 1)
        self.assertEqual(self.requests[SYNOP, 1], 0)
        self.assertNotIn(SYNOP, entry.data["products"])
        registry = er.async_get(self.hass)
        old = registry.async_get_or_create(
            "sensor",
            "vedur_is",
            "location_station_1_official_synop",
            config_entry=entry,
        )
        self.hass.config_entries.async_update_entry(
            entry,
            data={
                **entry.data,
                "products": {
                    **entry.data["products"],
                    SYNOP: [1, "Reykjavík", CATALOGUE[1]["lat"], CATALOGUE[1]["lon"]],
                },
            },
        )
        self.assertTrue(await self.hass.config_entries.async_reload(entry.entry_id))
        await self.settle()
        self.assertIsNone(registry.async_get(old.entity_id))
        self.assertEqual(self.entity(entry, f"{FORECASTS}_hourly").state, "cloudy")
        self.assertEqual(self.requests[SYNOP, 1], 0)

    def put(self, source, sid=1474, state="not_home", **attrs):
        lat, lon = CATALOGUE[sid]["lat"], CATALOGUE[sid]["lon"]
        self.hass.states.async_set(
            source,
            state,
            {
                "latitude": lat,
                "longitude": lon,
                "friendly_name": "Public test location",
                **attrs,
            },
        )

    async def settle(self):
        await self.hass.async_block_till_done()
        for _ in range(5):
            tasks = [
                t
                for e in self.entries
                if hasattr(e, "runtime_data")
                for runtime in (
                    e.runtime_data.locations.values()
                    if hasattr(e.runtime_data, "locations")
                    else [e.runtime_data]
                )
                for t in runtime._work
                if not t.done()
            ]
            if tasks:
                await asyncio.wait_for(
                    asyncio.gather(*tasks, return_exceptions=True), 5
                )
            await self.hass.async_block_till_done()

    async def setup_location(self, source="zone.home", **overrides):
        entry = await add_saved_entry(
            self.hass,
            f"location_pilot_{source}",
            {
                "location_pilot": 1,
                "source_entity_id": source,
                "observation_override": int(overrides["observation_override"])
                if overrides.get("observation_override")
                else None,
                "forecast_override": int(overrides["forecast_override"])
                if overrides.get("forecast_override")
                else None,
            },
            "Home"
            if source == "zone.home"
            else self.hass.states.get(source).name
            if self.hass.states.get(source)
            else source,
        )
        self.entries.append(entry)
        await self.settle()
        self.assertEqual(
            len(
                er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
            ),
            11,
        )
        return entry

    def entity(self, entry, suffix):
        prefix = f"location_{entry.runtime_data.identity}_"
        entity_id = next(
            e.entity_id
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
            if e.unique_id == prefix + suffix
        )
        return self.hass.states.get(entity_id)

    def temperature(self, entry):
        return self.entity(entry, f"{OBSERVATIONS}_temperature")

    def selection(self, entry, product=OBSERVATIONS):
        return self.entity(entry, f"{product}_selection")

    async def get_forecasts(self, entry):
        entity = self.entity(entry, f"{FORECASTS}_hourly")
        result = await self.hass.services.async_call(
            "weather",
            "get_forecasts",
            {"entity_id": entity.entity_id, "type": "hourly"},
            blocking=True,
            return_response=True,
        )
        return result[entity.entity_id]["forecast"]

    async def refresh(self, entry, product, sid):
        c = entry.runtime_data._leases[(product, sid)].coordinator
        c.gate.next_allowed = 0
        await c.async_refresh()
        await self.settle()

    async def test_home_captured_observations_and_forecast_are_separate(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location(forecast_override="1470")
        row = self.observations[1474][0]
        temperature = self.temperature(entry)
        self.assertEqual(float(temperature.state), row["t"])
        self.assertEqual(temperature.attributes["station_id"], 1474)
        self.assertIn(row["time"], temperature.attributes["observation_time"])
        self.assertEqual(temperature.attributes["unit_of_measurement"], "°C")
        self.assertEqual(
            self.entity(entry, f"{OBSERVATIONS}_wind_speed").attributes[
                "unit_of_measurement"
            ],
            "m/s",
        )
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        self.assertEqual(weather.state, "rainy")
        self.assertNotIn("temperature", weather.attributes)
        self.assertEqual(weather.attributes["forecast_station_id"], 1470)
        rows = await self.get_forecasts(entry)
        self.assertEqual(rows[1]["precipitation"], 0.2)
        self.assertEqual(rows[1]["temperature"], 9)
        self.assertEqual(
            set(self.requests),
            {(OBSERVATIONS, 1474), (OBSERVATIONS, 31475), (FORECASTS, 1470)},
        )
        for state in (temperature, weather, self.selection(entry)):
            self.assertNotIn("latitude", state.attributes)
            self.assertNotIn("longitude", state.attributes)

    async def test_people_share_requests_unload_one_keeps_other(self):
        self.put("person.first")
        self.put("person.second")
        first = await self.setup_location("person.first")
        second = await self.setup_location("person.second")
        before = dict(self.requests)
        self.assertTrue(all(n == 1 for n in before.values()))
        self.assertIs(
            first.runtime_data.coordinator(OBSERVATIONS),
            second.runtime_data.coordinator(OBSERVATIONS),
        )
        await self.hass.config_entries.async_unload(first.entry_id)
        self.assertEqual(
            float(self.temperature(second).state), self.observations[1474][0]["t"]
        )
        await self.refresh(second, OBSERVATIONS, 1474)
        self.assertEqual(self.requests[(OBSERVATIONS, 1474)], 2)

    async def test_tracker_moves_reuses_identity_and_drops_old_place_before_fetch(self):
        self.put("device_tracker.route")
        entry = await self.setup_location("device_tracker.route")
        original = self.temperature(entry).entity_id
        self.blocks[(OBSERVATIONS, 3470)] = asyncio.Event()
        self.put("device_tracker.route", 3470)
        await self.hass.async_block_till_done()
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.blocks[(OBSERVATIONS, 3470)].set()
        await self.settle()
        self.assertEqual(self.temperature(entry).entity_id, original)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 3470)
        self.assertEqual(
            float(self.temperature(entry).state), self.observations[3470][0]["t"]
        )

    async def test_missing_invalid_and_unavailable_source_never_keep_old_weather(self):
        self.put("person.first")
        entry = await self.setup_location("person.first")
        for state, attrs in (
            ("unavailable", {"latitude": 64.07, "longitude": -21.91}),
            ("unknown", {"latitude": 64.07, "longitude": -21.91}),
            ("home", {"latitude": 64.07}),
            ("not_home", {"latitude": "64.07", "longitude": -21.91}),
            ("not_home", {}),
        ):
            self.hass.states.async_set("person.first", state, attrs)
            await self.settle()
            self.assertEqual(self.temperature(entry).state, "unavailable")
            self.assertEqual(self.selection(entry).state, "invalid_location")
            self.assertFalse(entry.runtime_data._leases)
        self.hass.states.async_remove("person.first")
        await self.settle()
        self.assertEqual(self.selection(entry).state, "invalid_location")

    async def test_person_zone_updates_and_ambiguous_names_but_tracker_no_zone_guess(
        self,
    ):
        self.put("zone.work", state="0", friendly_name="Work")
        self.hass.states.async_set("person.first", "Work")
        person = await self.setup_location("person.first")
        self.assertEqual(self.temperature(person).attributes["station_id"], 1474)
        self.put("zone.work", 3470, state="0", friendly_name="Work")
        await self.settle()
        self.assertEqual(self.temperature(person).attributes["station_id"], 3470)
        self.put("zone.duplicate", state="0", friendly_name="Work")
        await self.settle()
        self.assertEqual(self.selection(person).state, "invalid_location")
        self.hass.states.async_set("device_tracker.route", "Work")
        tracker = await self.setup_location("device_tracker.route")
        self.assertEqual(self.selection(tracker).state, "invalid_location")

    async def test_null_wind_does_not_switch_station_or_fill_from_neighbour(self):
        self.observations[1474][0]["f"] = None
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        wind = self.entity(entry, f"{OBSERVATIONS}_wind_speed")
        self.assertEqual(wind.state, "unknown")
        self.assertEqual(wind.attributes["station_id"], 1474)
        self.assertEqual(self.selection(entry).state, "nearest")

    async def test_no_temperature_selects_close_backup_then_recovers(self):
        original = self.observations[1474][0]["t"]
        self.observations[1474][0]["t"] = None
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        self.assertEqual(self.temperature(entry).attributes["station_id"], 31475)
        self.assertEqual(self.selection(entry).state, "nearby_fallback")
        self.assertEqual(self.selection(entry).attributes["nearest_station_id"], 1474)
        self.observations[1474][0]["t"] = original
        await self.refresh(entry, OBSERVATIONS, 1474)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)
        self.assertEqual(self.selection(entry).state, "nearest")

    async def test_expiry_switches_only_to_fresh_close_backup_without_poll(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        old = entry.runtime_data._leases[(OBSERVATIONS, 1474)].coordinator
        self.wall += timedelta(minutes=15)
        # Synthetic newer observation at backup, not a timestamp-edited capture claim.
        self.observations[31475][0]["time"] = self.wall.isoformat()
        await self.refresh(entry, OBSERVATIONS, 31475)
        self.wall += timedelta(minutes=6)
        before = dict(self.requests)
        old._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.temperature(entry).attributes["station_id"], 31475)
        self.assertEqual(self.selection(entry).state, "nearby_fallback")
        self.assertEqual(self.requests, before)

    async def test_override_never_falls_back_and_out_of_range_does_not_fetch(self):
        self.observations[1474][0]["t"] = None
        self.put("zone.home", state="0")
        entry = await self.setup_location(
            observation_override="1474", forecast_override="3470"
        )
        self.assertEqual(self.selection(entry).state, "override_unavailable")
        self.assertEqual(
            self.selection(entry, FORECASTS).state, "override_out_of_range"
        )
        self.assertEqual(set(self.requests), {(OBSERVATIONS, 1474)})

    async def test_far_away_location_never_uses_distant_station(self):
        self.hass.states.async_set(
            "person.first", "not_home", {"latitude": 51.5, "longitude": -0.1}
        )
        entry = await self.setup_location("person.first")
        self.assertEqual(self.selection(entry).state, "out_of_range")
        self.assertEqual(self.selection(entry, FORECASTS).state, "out_of_range")
        self.assertFalse(self.requests)

    async def test_late_response_after_move_cannot_restore_old_station(self):
        self.put("zone.home", state="0")
        home = await self.setup_location()
        self.put("device_tracker.route")
        tracker = await self.setup_location("device_tracker.route")
        block = self.blocks[(OBSERVATIONS, 1474)] = asyncio.Event()
        c = home.runtime_data.coordinator(OBSERVATIONS)
        c.gate.next_allowed = 0
        fetch = asyncio.create_task(c.async_refresh())
        for _ in range(100):
            if self.requests[(OBSERVATIONS, 1474)] == 2:
                break
            await asyncio.sleep(0.01)
        self.put("device_tracker.route", 3470)
        await self.settle()
        self.assertEqual(self.temperature(tracker).attributes["station_id"], 3470)
        block.set()
        await fetch
        await self.settle()
        self.assertEqual(self.temperature(tracker).attributes["station_id"], 3470)
        self.assertEqual(self.temperature(home).attributes["station_id"], 1474)

    async def test_forecast_subscribers_invalidated_on_lost_location(self):
        self.put("device_tracker.route")
        entry = await self.setup_location("device_tracker.route")
        weather = self.entity(entry, f"{FORECASTS}_hourly")
        entity = self.hass.data["weather"].get_entity(weather.entity_id)
        updates = []
        unsub = entity.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsub)
        entry.runtime_data._publish()
        await self.settle()
        self.assertEqual(updates, [], "unchanged forecasts must not be broadcast again")
        self.hass.states.async_remove("device_tracker.route")
        await self.settle()
        self.assertIsNone(updates[-1])
        self.assertIsNone(await entity.async_forecast_hourly())
        self.assertEqual(self.hass.states.get(weather.entity_id).state, "unavailable")

    async def test_reconfigure_override_keeps_registry_and_duplicate_aborts(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        runtime = entry.runtime_data
        backup = runtime._leases[(OBSERVATIONS, 31475)].coordinator
        observed_at = backup.state.sample.time.isoformat()
        requested = self.requests.copy()
        ids = {
            e.entity_id
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
        }
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"],
            {"observation_override": "31475", "forecast_override": "1470"},
        )
        self.assertEqual(result["reason"], "reconfigure_successful")
        await self.settle()
        self.assertEqual(entry.data["observation_override"], 31475)
        self.assertIs(entry.runtime_data, runtime)
        self.assertIs(runtime.coordinator(OBSERVATIONS), backup)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 31475)
        self.assertEqual(
            self.temperature(entry).attributes["observation_time"], observed_at
        )
        self.assertEqual(
            self.selection(entry, FORECASTS).attributes["station_id"], 1470
        )
        self.assertEqual(self.requests - requested, {(FORECASTS, 1470): 1})
        self.assertEqual(
            ids,
            {
                e.entity_id
                for e in er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
            },
        )
        flow = await self.start_public_flow("place_location")
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"source_entity_id": "zone.home"}
        )
        self.assertEqual(result["reason"], "already_configured")

    async def test_reconfigure_out_of_range_clears_observations_but_keeps_forecast(
        self,
    ):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        runtime = entry.runtime_data
        forecast = runtime.coordinator(FORECASTS)
        requests = self.requests.copy()
        flow = await self.hass.config_entries.flow.async_init(
            "vedur_is", context={"source": "reconfigure", "entry_id": entry.entry_id}
        )
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"observation_override": "3470"}
        )
        await self.settle()
        self.assertEqual(result["reason"], "reconfigure_successful")
        self.assertEqual(self.selection(entry).state, "override_out_of_range")
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.assertIs(runtime.coordinator(FORECASTS), forecast)
        self.assertTrue(await self.get_forecasts(entry))
        self.assertEqual(self.requests, requests)

    async def test_source_updates_same_station_do_not_refetch_or_rename(self):
        self.put("device_tracker.route")
        entry = await self.setup_location("device_tracker.route")
        original = self.temperature(entry)
        before = dict(self.requests)
        for delta in (0.00001, 0.00002, 0.00003):
            self.put(
                "device_tracker.route",
                latitude=CATALOGUE[1474]["lat"] + delta,
                friendly_name="Different destination",
            )
            await self.settle()
        self.assertEqual(self.requests, before)
        self.assertEqual(self.temperature(entry).entity_id, original.entity_id)
        self.assertEqual(
            self.temperature(entry).attributes["friendly_name"],
            original.attributes["friendly_name"],
        )

    async def test_reload_without_other_owners_retains_original_measurement(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        old = entry.runtime_data
        original = self.temperature(entry).attributes["observation_time"]
        before = dict(self.requests)
        await self.hass.config_entries.async_reload(entry.entry_id)
        await self.settle()
        self.assertTrue(old._stopped)
        self.assertFalse(old.listeners)
        self.assertFalse(old._leases)
        self.assertEqual(self.requests, before)
        self.assertEqual(
            self.temperature(entry).attributes["observation_time"], original
        )

    async def test_forecast_failure_does_not_change_observation_station(self):
        self.forecasts[1474] = {"today": [], "nextDays": []}
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)
        self.assertEqual(self.selection(entry, FORECASTS).state, "nearby_fallback")
        self.assertEqual(
            self.selection(entry, FORECASTS).attributes["station_id"], 31475
        )
        self.assertEqual(len(await self.get_forecasts(entry)), 8)

    async def test_weather_failure_retains_briefly_then_does_not_claim_freshness(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location(
            observation_override="1474", forecast_override="1474"
        )
        original = self.temperature(entry).attributes["observation_time"]
        self.failures[(OBSERVATIONS, 1474)] = 503
        await self.refresh(entry, OBSERVATIONS, 1474)
        self.assertEqual(self.temperature(entry).attributes["data_status"], "retained")
        self.assertEqual(
            self.temperature(entry).attributes["observation_time"], original
        )
        self.wall += timedelta(minutes=21)
        entry.runtime_data._leases[(OBSERVATIONS, 1474)].coordinator._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.assertEqual(self.selection(entry).state, "override_unavailable")
        self.assertEqual(
            self.selection(entry).attributes["candidate_statuses"], {"1474": "stale"}
        )

    async def test_one_field_expires_without_erasing_fresh_temperature(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location(observation_override="1474")
        c = entry.runtime_data.coordinator(OBSERVATIONS)
        self.wall += timedelta(minutes=21)
        self.observations[1474][0].update(time=self.wall.isoformat(), rh=None)
        await self.refresh(entry, OBSERVATIONS, 1474)
        self.assertEqual(self.temperature(entry).attributes["data_status"], "current")
        humidity = self.entity(entry, f"{OBSERVATIONS}_humidity")
        self.assertTrue(c.states["humidity"].sample.expired)
        self.assertEqual(humidity.state, "unavailable")
        self.assertEqual(self.selection(entry).state, "override")
        details = self.selection(entry).attributes["field_statuses"]["humidity"]
        self.assertEqual(details["status"], "stale")
        self.assertIsNotNone(details["observation_time"])

    async def test_cancel_pending_location_does_not_leak_request_or_restore_on_completion(
        self,
    ):
        self.put("device_tracker.route")
        block = self.blocks[(OBSERVATIONS, 3470)] = asyncio.Event()
        entry = await self.setup_location("device_tracker.route")
        self.put("device_tracker.route", 3470)
        for _ in range(100):
            if self.requests[(OBSERVATIONS, 3470)]:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(self.requests[(OBSERVATIONS, 3470)], 1)
        self.hass.states.async_set("device_tracker.route", "unavailable")
        await self.settle()
        block.set()
        await self.settle()
        self.assertFalse(entry.runtime_data._leases)
        self.assertFalse(entry.runtime_data._pending)
        self.assertEqual(self.selection(entry).state, "invalid_location")
        self.assertFalse(station_runtime(self.hass)._slots)

    async def test_home_zone_changes_even_when_person_state_does_not(self):
        self.put("zone.home", state="0")
        self.hass.states.async_set("person.first", "home")
        entry = await self.setup_location("person.first")
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)
        self.put("zone.home", 3470, state="0")
        await self.settle()
        self.assertEqual(self.temperature(entry).attributes["station_id"], 3470)
        self.hass.states.async_set("zone.home", "unavailable")
        await self.settle()
        self.assertEqual(self.selection(entry).state, "invalid_location")

    async def test_location_uses_catalogue_coordinates_and_shares_request(self):
        # A synthetic relocation proves the old built-in coordinates aren't used.
        self.catalogue_rows[1474]["lat"] += 1
        self.put("person.first")
        self.put("person.second")
        first = await self.setup_location("person.first", observation_override="1474")
        second = await self.setup_location("person.second", observation_override="1474")
        self.assertEqual(self.selection(first).state, "override_out_of_range")
        self.assertEqual(self.selection(second).state, "override_out_of_range")
        self.assertNotIn((OBSERVATIONS, 1474), self.requests)
        self.assertEqual(self.catalogue_requests, [{"active": "true"}])

    async def test_catalogue_deduplicates_refresh_and_backs_off_after_failure(self):
        api = station_runtime(self.hass).observation_api
        now = 100.0
        api._catalogue_clock = lambda: now
        first, second = await asyncio.gather(api.catalogue(), api.catalogue())
        self.assertIs(first, second)
        self.assertEqual(len(self.catalogue_requests), 1)
        self.assertEqual(first["sk", 1].latitude, CATALOGUE[1]["lat"])
        self.assertEqual(first["sj", 1470].latitude, CATALOGUE[1470]["lat"])

        now += CATALOGUE_TTL
        self.catalogue_status = 503
        for _ in range(2):
            with self.assertRaisesRegex(ApiError, "http_503"):
                await api.catalogue()
        self.assertEqual(len(self.catalogue_requests), 2)
        now += 60
        self.catalogue_status = 200
        self.catalogue_rows[1470]["lat"] += 0.1
        updated = await api.catalogue()
        self.assertNotEqual(updated["sj", 1470], first["sj", 1470])
        self.assertEqual(len(self.catalogue_requests), 3)

    async def test_observation_admission_does_not_expand_forecasts(self):
        self.assertEqual(
            set(PILOT_STATIONS), {1470, 1474, 31475, 3470, 3229, 3471, 4380, 5960}
        )
        self.assertEqual(set(FORECAST_STATIONS), {1470, 1474, 31475, 3470})
        self.put("person.first", 4380)
        entry = await self.setup_location("person.first")
        self.assertEqual(float(self.temperature(entry).state), 7.23)
        for field in ("humidity", "wind_speed", "wind_gust", "sea_level_pressure"):
            self.assertEqual(
                self.entity(entry, f"{OBSERVATIONS}_{field}").state, "unknown"
            )
        self.assertEqual(self.selection(entry, FORECASTS).state, "out_of_range")
        self.assertEqual(set(self.requests), {(OBSERVATIONS, 4380)})

    async def test_new_nearby_station_fallback_recovery_and_sharing(self):
        self.put("person.first", 3471)
        self.put("person.second", 3471)
        first = await self.setup_location("person.first")
        second = await self.setup_location("person.second")
        self.assertEqual(self.temperature(first).attributes["station_id"], 3471)
        self.assertEqual(
            self.selection(first, FORECASTS).attributes["station_id"], 3470
        )
        self.assertEqual(
            set(self.requests),
            {(OBSERVATIONS, 3470), (OBSERVATIONS, 3471), (FORECASTS, 3470)},
        )
        self.assertTrue(all(count == 1 for count in self.requests.values()))
        # Refresh only the backup, then let the nearer station expire. No API
        # failure or new location is needed to trigger honest expiry/fallback.
        self.wall += timedelta(minutes=15)
        self.observations[3470][0]["time"] = self.wall.isoformat()
        self.observations[3470][0]["rh"] = None
        await self.refresh(first, OBSERVATIONS, 3470)
        self.wall += timedelta(minutes=11)
        first.runtime_data._publish()
        second.runtime_data._publish()
        await self.hass.async_block_till_done()
        for entry in (first, second):
            self.assertEqual(self.selection(entry).state, "nearby_fallback")
            self.assertEqual(self.temperature(entry).attributes["station_id"], 3470)
            self.assertLess(self.selection(entry).attributes["station_distance_km"], 2)
        # Give the unselected station fresh humidity but no fresh temperature.
        # Never borrow that field to fill the selected station's expired humidity.
        original_temperature = self.observations[3471][0]["t"]
        self.observations[3471][0].update(time=self.wall.isoformat(), t=None, rh=65)
        await self.refresh(first, OBSERVATIONS, 3471)
        humidity = self.entity(first, f"{OBSERVATIONS}_humidity")
        self.assertEqual(humidity.state, "unavailable")
        # HA omits custom attributes on unavailable value entities; the selection
        # diagnostic remains available and explains the selected field's age.
        diagnostic = self.selection(first)
        self.assertEqual(diagnostic.attributes["station_id"], 3470)
        self.assertEqual(
            diagnostic.attributes["field_statuses"]["humidity"]["status"], "stale"
        )
        self.observations[3471][0]["t"] = original_temperature
        await self.refresh(first, OBSERVATIONS, 3471)
        self.assertEqual(self.selection(first).state, "nearest")
        self.assertEqual(self.temperature(second).attributes["station_id"], 3471)

    async def test_new_station_move_preserves_identity_and_respects_range(self):
        self.put("device_tracker.route", 1470)
        entry = await self.setup_location("device_tracker.route")
        entity_id = self.temperature(entry).entity_id
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1470)
        self.assertEqual(set(self.requests), {(OBSERVATIONS, 1470), (FORECASTS, 1470)})
        self.put("device_tracker.route", 5960)
        await self.settle()
        self.assertEqual(self.temperature(entry).entity_id, entity_id)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 5960)
        self.assertEqual(float(self.temperature(entry).state), 5.36)
        self.assertEqual(self.selection(entry, FORECASTS).state, "out_of_range")
        self.observations[5960] = []
        self.wall += timedelta(minutes=31)
        await self.refresh(entry, OBSERVATIONS, 5960)
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.assertEqual(self.selection(entry).state, "no_usable_nearby_candidate")
        self.assertEqual(set(entry.runtime_data._leases), {(OBSERVATIONS, 5960)})

    async def test_restart_does_not_restore_old_location_or_values(self):
        self.put("person.first")
        entry = await self.setup_location("person.first")
        ids = {
            e.entity_id
            for e in er.async_entries_for_config_entry(
                er.async_get(self.hass), entry.entry_id
            )
        }
        old = entry.runtime_data
        await self.hass.async_start()
        await self.hass.async_stop()
        self.assertTrue(old._stopped)
        self.assertFalse(old._leases)
        self.hass = HomeAssistant(self.temp.name)
        loader.async_setup(self.hass)
        await bootstrap.async_from_config_dict(
            {"homeassistant": {"name": "Restart locations test", "country": "IS"}},
            self.hass,
        )
        self.entries = self.hass.config_entries.async_entries("vedur_is")
        self.assertEqual(len(self.entries), 1)
        await self.settle()
        entry = self.entries[0]
        self.assertEqual(
            ids,
            {
                e.entity_id
                for e in er.async_entries_for_config_entry(
                    er.async_get(self.hass), entry.entry_id
                )
            },
        )
        self.assertEqual(self.selection(entry).state, "invalid_location")
        self.assertEqual(self.temperature(entry).state, "unavailable")
        for product, stations in (
            (OBSERVATIONS, PILOT_STATIONS),
            (FORECASTS, FORECAST_STATIONS),
        ):
            for sid in stations:
                self.failures[(product, sid)] = 503
        self.put("person.first")
        await self.settle()
        self.assertEqual(self.temperature(entry).state, "unavailable")
        self.assertEqual(
            self.selection(entry).attributes["candidate_last_results"]["1474"],
            "http_503",
        )

    async def test_forecast_expiry_notifies_without_new_requests(self):
        self.put("person.first")
        entry = await self.setup_location("person.first", forecast_override="1474")
        state = self.entity(entry, f"{FORECASTS}_hourly")
        weather = self.hass.data["weather"].get_entity(state.entity_id)
        updates = []
        unsubscribe = weather.async_subscribe_forecast("hourly", updates.append)
        self.addCleanup(unsubscribe)
        before = dict(self.requests)
        self.wall += timedelta(hours=1, seconds=1)
        entry.runtime_data._leases[(FORECASTS, 1474)].coordinator._tick()
        await self.hass.async_block_till_done()
        self.assertIsNone(updates[-1])
        self.assertEqual(self.selection(entry, FORECASTS).state, "override_unavailable")
        self.assertEqual(self.requests, before)

    async def test_all_stale_candidates_keep_diagnostic_times_not_values(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        original = self.temperature(entry).attributes["observation_time"]
        before = dict(self.requests)
        self.wall += timedelta(hours=1, seconds=1)
        entry.runtime_data._publish()
        await self.hass.async_block_till_done()
        self.assertEqual(self.temperature(entry).state, "unavailable")
        obs = self.selection(entry)
        self.assertIsNone(obs.attributes["station_id"])
        details = obs.attributes["candidate_details"]
        self.assertEqual(set(details), {"1474", "31475"})
        temp = details["1474"]["field_statuses"]["temperature"]
        self.assertEqual(temp["status"], "stale")
        self.assertEqual(temp["observation_time"], original)
        self.assertIsNotNone(temp["expires_at"])
        self.assertNotIn("value", temp)
        forecast = self.selection(entry, FORECASTS).attributes["candidate_details"]
        for detail in forecast.values():
            self.assertEqual(detail["data_status"], "expired")
            self.assertEqual(detail["expiry_reason"], "check_overdue")
            self.assertIsNotNone(detail["last_successful_check"])
            self.assertIsNotNone(detail["content_changed_at"])
        self.assertEqual(self.requests, before)

    async def test_cancelled_stop_continues_cleanup_and_other_callers_join(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location()
        runtime = entry.runtime_data
        lease = runtime._leases[(OBSERVATIONS, 1474)]
        release = lease.release
        entered, proceed = asyncio.Event(), asyncio.Event()

        async def slow_release():
            entered.set()
            await proceed.wait()
            await release()

        with patch.object(lease, "release", slow_release):
            first = asyncio.create_task(runtime.stop())
            await asyncio.wait_for(entered.wait(), 5)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(runtime.stop())
            try:
                await asyncio.sleep(0)
                self.assertFalse(second.done(), "stop must join unfinished cleanup")
            finally:
                proceed.set()
                await second
                # Also clean up when running this regression against the old code.
                await release()
        self.assertFalse(runtime._leases)
        self.assertFalse(runtime._unsubscribers)
        self.assertFalse(runtime.listeners)
        self.assertFalse(runtime.pool._slots)

    async def test_rapid_move_away_back_rejoins_original_shared_requests(self):
        self.put("zone.home", state="0")
        home = await self.setup_location()
        self.put("device_tracker.route")
        entry = await self.setup_location("device_tracker.route")
        original_id = self.temperature(entry).entity_id
        before = dict(self.requests)
        block = self.blocks[(OBSERVATIONS, 3470)] = asyncio.Event()
        self.put("device_tracker.route", 3470)
        for _ in range(100):
            if self.requests[(OBSERVATIONS, 3470)]:
                break
            await asyncio.sleep(0.01)
        self.assertEqual(self.requests[(OBSERVATIONS, 3470)], 1)
        self.put("device_tracker.route", 1474)
        await self.settle()
        block.set()
        await self.settle()
        self.assertEqual(self.temperature(entry).entity_id, original_id)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)
        self.assertIs(
            entry.runtime_data.coordinator(OBSERVATIONS),
            home.runtime_data.coordinator(OBSERVATIONS),
        )
        for key, count in before.items():
            self.assertEqual(self.requests[key], count)
        self.assertFalse(entry.runtime_data._pending)
        self.assertNotIn((OBSERVATIONS, 3470), entry.runtime_data.pool._slots)

    async def test_location_setup_failure_releases_listeners_and_shared_ownership(self):
        self.put("zone.home", state="0")
        home = await self.setup_location()
        self.put("person.first")
        entry = await self.setup_location("person.first")
        await self.hass.config_entries.async_unload(entry.entry_id)
        with patch.object(
            self.hass.config_entries,
            "async_forward_entry_setups",
            side_effect=RuntimeError("synthetic platform failure"),
        ):
            self.assertFalse(await self.hass.config_entries.async_setup(entry.entry_id))
        runtime = entry.runtime_data
        self.assertTrue(runtime._stopped)
        self.assertIsNone(runtime._source_listener)
        self.assertFalse(runtime._leases)
        self.assertFalse(runtime._pending)
        self.assertTrue(all(slot.users == 1 for slot in runtime.pool._slots.values()))
        self.assertNotEqual(self.temperature(home).state, "unavailable")

    async def test_move_back_during_station_close_restores_only_the_same_station(
        self,
    ):
        self.put("device_tracker.route")
        entry = await self.setup_location("device_tracker.route")
        runtime = entry.runtime_data
        original = runtime.coordinator(OBSERVATIONS)
        stop = original.stop
        entered, proceed = asyncio.Event(), asyncio.Event()

        async def slow_stop():
            entered.set()
            await proceed.wait()
            await stop()

        before = dict(self.requests)
        with patch.object(original, "stop", slow_stop):
            self.put("device_tracker.route", 3470)
            await asyncio.wait_for(entered.wait(), 5)
            try:
                self.put("device_tracker.route", 1474)
                await self.hass.async_block_till_done()
                self.assertEqual(self.temperature(entry).state, "unavailable")
                self.assertEqual(self.requests[(OBSERVATIONS, 1474)], 1)
            finally:
                proceed.set()
            await self.settle()
        self.assertFalse(runtime._pending)
        self.assertNotIn((OBSERVATIONS, 3470), runtime.pool._slots)
        self.assertTrue(all(slot.users == 1 for slot in runtime.pool._slots.values()))
        for key, count in before.items():
            self.assertEqual(self.requests[key], count)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)
        self.assertEqual(
            self.selection(entry).attributes["candidate_statuses"]["1474"], "current"
        )
        await self.refresh(entry, OBSERVATIONS, 1474)
        self.assertEqual(self.temperature(entry).attributes["station_id"], 1474)

    async def test_location_failed_unload_preserves_live_ownership(self):
        from custom_components.vedur_is import async_unload_entry

        self.put("zone.home", state="0")
        entry = await self.setup_location()
        runtime = entry.runtime_data
        with patch.object(
            self.hass.config_entries, "async_unload_platforms", return_value=False
        ):
            self.assertFalse(await async_unload_entry(self.hass, entry))
        self.assertFalse(runtime._stopped)
        self.assertTrue(runtime._leases)
        self.assertTrue(runtime._source_listener)
        self.assertTrue(await self.get_forecasts(entry))

    async def test_rejected_humidity_is_explained_through_failure_and_recovery(self):
        self.put("zone.home", state="0")
        entry = await self.setup_location(observation_override="1474")
        self.observations[1474][0]["rh"] = 101
        await self.refresh(entry, OBSERVATIONS, 1474)
        humidity = self.entity(entry, f"{OBSERVATIONS}_humidity")
        self.assertEqual(humidity.state, "unknown")
        self.assertEqual(
            humidity.attributes["quality_flags"], ["humidity_outside_nominal_range"]
        )
        self.failures[(OBSERVATIONS, 1474)] = 503
        await self.refresh(entry, OBSERVATIONS, 1474)
        details = self.selection(entry).attributes["field_statuses"]["humidity"]
        self.assertEqual(details["status"], "quality_rejected")
        self.assertEqual(details["latest_result"], "http_503")
        self.assertEqual(details["rejected_value"], 101)
        self.assertIn(self.observations[1474][0]["time"], details["rejected_time"])
        self.assertEqual(details["native_unit_of_measurement"], "%")
        self.assertEqual(details["source_field"], "rh")
        self.assertIsNone(details["observation_time"])
        # Even when temperature expires, the diagnostic must explain the rejection.
        self.wall += timedelta(minutes=31)
        entry.runtime_data._publish()
        await self.hass.async_block_till_done()
        details = self.selection(entry).attributes["candidate_details"]["1474"]
        self.assertEqual(details["field_statuses"]["humidity"]["rejected_value"], 101)
        self.failures.clear()
        self.observations[1474][0].update(time=self.wall.isoformat(), rh=75)
        await self.refresh(entry, OBSERVATIONS, 1474)
        self.assertEqual(self.entity(entry, f"{OBSERVATIONS}_humidity").state, "75")
        details = self.selection(entry).attributes["field_statuses"]["humidity"]
        self.assertIsNone(details["rejected_value"])
        self.assertIsNone(details["rejected_time"])
        self.assertEqual(details["quality_flags"], [])

    async def test_location_sensor_units_survive_movement_and_reload_without_cache_mutation(
        self,
    ):
        self.put("person.first")
        self.put("person.second")
        first = await self.setup_location("person.first")
        second = await self.setup_location("person.second")
        registry = er.async_get(self.hass)
        for field, unit in (("temperature", "°F"), ("wind_speed", "km/h")):
            registry.async_update_entity_options(
                self.entity(first, f"{OBSERVATIONS}_{field}").entity_id,
                "sensor",
                {"unit_of_measurement": unit},
            )
        await self.hass.async_block_till_done()
        for entry, sid, fahrenheit in ((first, 1474, True), (second, 1474, False)):
            expected = self.observations[sid][0]["t"]
            self.assertAlmostEqual(
                float(self.temperature(entry).state),
                expected * 1.8 + 32 if fahrenheit else expected,
            )
        self.assertAlmostEqual(
            float(self.entity(first, f"{OBSERVATIONS}_wind_speed").state),
            self.observations[1474][0]["f"] * 3.6,
        )
        self.assertEqual(
            self.entity(second, f"{OBSERVATIONS}_wind_speed").attributes[
                "unit_of_measurement"
            ],
            "m/s",
        )
        self.put("person.first", 3470)
        await self.settle()
        self.assertAlmostEqual(
            float(self.temperature(first).state),
            self.observations[3470][0]["t"] * 1.8 + 32,
        )
        # Keep the new station owned so reload reuses its original unconverted sample.
        self.put("person.second", 3470)
        await self.settle()
        await self.hass.config_entries.async_reload(first.entry_id)
        await self.settle()
        self.assertEqual(
            self.temperature(first).attributes["unit_of_measurement"], "°F"
        )
        self.assertEqual(
            self.entity(first, f"{OBSERVATIONS}_wind_speed").attributes[
                "unit_of_measurement"
            ],
            "km/h",
        )
        self.assertAlmostEqual(
            float(self.temperature(first).state),
            self.observations[3470][0]["t"] * 1.8 + 32,
        )
        self.assertEqual(
            first.runtime_data.coordinator(OBSERVATIONS).state.sample.value,
            self.observations[3470][0]["t"],
        )

    async def test_location_forecast_units_are_per_entity_and_do_not_change_source(
        self,
    ):
        self.put("person.first")
        self.put("person.second")
        first = await self.setup_location("person.first", forecast_override="1470")
        second = await self.setup_location("person.second", forecast_override="1470")
        before = dict(self.requests)
        original = await self.get_forecasts(second)
        registry = er.async_get(self.hass)
        registry.async_update_entity_options(
            self.entity(first, f"{FORECASTS}_hourly").entity_id,
            "weather",
            {
                "temperature_unit": "°F",
                "wind_speed_unit": "m/s",
                "precipitation_unit": "in",
            },
        )
        await self.hass.async_block_till_done()
        rows = await self.get_forecasts(first)
        self.assertEqual(rows[1]["temperature"], 48)
        self.assertEqual(rows[1]["wind_speed"], 6)
        self.assertEqual(rows[1]["precipitation"], 0.01)
        self.assertNotIn("precipitation", rows[0])
        self.assertEqual(await self.get_forecasts(second), original)
        await self.hass.config_entries.async_reload(first.entry_id)
        await self.settle()
        self.assertEqual(await self.get_forecasts(first), rows)
        self.assertEqual(self.requests, before)

    async def test_rejected_direction_keeps_raw_context_and_native_units(self):
        self.observations[1474][0].update(d=0, f=2, d_txt="Calm")
        self.put("zone.home", state="0")
        entry = await self.setup_location(observation_override="1474")
        direction = self.entity(entry, f"{OBSERVATIONS}_wind_direction")
        self.assertEqual(direction.state, "unknown")
        details = self.selection(entry).attributes["field_statuses"]["wind_direction"]
        for attrs in (direction.attributes, details):
            self.assertEqual(attrs["rejected_value"], 0)
            self.assertEqual(attrs["raw_direction"], 0)
            self.assertEqual(attrs["raw_direction_text"], "Calm")
            self.assertEqual(attrs["same_row_wind_speed_m_s"], 2)
            self.assertEqual(attrs["native_unit_of_measurement"], "°")
            self.assertEqual(
                attrs["quality_flags"],
                ["ambiguous_zero_direction", "provider_direction_calm"],
            )
