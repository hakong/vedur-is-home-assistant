"""Verify the research scaffold cannot silently replace a production entry."""

import json
import tempfile
import unittest
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

try:
    from homeassistant import bootstrap, loader
    from homeassistant.config_entries import ConfigEntry, ConfigEntryState
    from homeassistant.core import HomeAssistant
    from homeassistant.exceptions import ConfigEntryError
    from homeassistant.helpers import entity_registry as er

    from custom_components.vedur_is import async_setup_entry, async_unload_entry
except ModuleNotFoundError:
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True


@unittest.skipUnless(
    HA_AVAILABLE, "Run the HA scaffold checks in a Home Assistant container"
)
class ScaffoldTests(unittest.IsolatedAsyncioTestCase):
    async def test_research_entry_has_no_platforms_or_network(self):
        entry = SimpleNamespace(data={"research_scaffold": True})
        self.assertTrue(await async_setup_entry(None, entry))
        self.assertTrue(await async_unload_entry(None, entry))

    async def test_existing_production_entry_is_rejected(self):
        with self.assertRaises(ConfigEntryError):
            await async_setup_entry(None, SimpleNamespace(data={"station_ids": [1474]}))

    async def test_legacy_entry_failure_leaves_registry_and_dashboard_restorable(self):
        legacy = {
            "station_ids": [1474],
            "enable_home_weather": True,
            "enable_person_weather": False,
        }
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory, "config")
            config.mkdir()
            dashboard = config / "weather-dashboard.json"
            dashboard.write_text(json.dumps({"entity": "weather.renamed_home"}))

            async def start(path):
                Path(path, "custom_components").symlink_to(
                    root / "custom_components", target_is_directory=True
                )
                hass = HomeAssistant(str(path))
                loader.async_setup(hass)
                await bootstrap.async_from_config_dict(
                    {"homeassistant": {"name": "Rollback test", "country": "IS"}}, hass
                )
                return hass

            hass = await start(config)
            try:
                entry = ConfigEntry(
                    version=1,
                    minor_version=1,
                    domain="vedur_is",
                    title="Legacy station",
                    data=legacy,
                    source="user",
                    options={},
                    unique_id=None,
                    discovery_keys={},
                    subentries_data={},
                )
                await hass.config_entries.async_add(entry)
                self.assertIs(entry.state, ConfigEntryState.SETUP_ERROR)
                registry = er.async_get(hass)
                old = registry.async_get_or_create(
                    "weather", "vedur_is", "vedur_is_home_weather", config_entry=entry
                )
                registry.async_update_entity(
                    old.entity_id, new_entity_id="weather.renamed_home"
                )
                with self.assertRaises(ConfigEntryError):
                    await async_setup_entry(hass, entry)
                self.assertEqual(dict(entry.data), legacy)
                self.assertEqual(
                    registry.async_get("weather.renamed_home").unique_id,
                    "vedur_is_home_weather",
                )
                entry_id = entry.entry_id
            finally:
                await hass.async_stop(force=True)

            backup = Path(directory, "restored")
            copytree(
                config,
                backup,
                ignore=lambda _path, names: {"custom_components"} & set(names),
            )
            restored = await start(backup)
            try:
                current = restored.config_entries.async_get_entry(entry_id)
                self.assertEqual(dict(current.data), legacy)
                current_entity = er.async_get(restored).async_get(
                    "weather.renamed_home"
                )
                self.assertEqual(current_entity.unique_id, "vedur_is_home_weather")
                self.assertEqual(
                    json.loads(Path(backup, dashboard.name).read_text())["entity"],
                    current_entity.entity_id,
                )
            finally:
                await restored.async_stop(force=True)

    async def test_unreviewed_or_invalid_station_cannot_bypass_flow(self):
        for station in (2862, 1, True, "1474", None):
            with self.assertRaises(ConfigEntryError):
                await async_setup_entry(
                    None,
                    SimpleNamespace(
                        data={
                            "research_pilot": 1,
                            "station": {"station": station},
                        }
                    ),
                )

    async def test_forecast_entry_is_strict_and_separate_from_observations(self):
        for data in (
            {"forecast_pilot": True, "station_id": 1474},
            {"forecast_pilot": 1, "station_id": "1474"},
            {"forecast_pilot": 1, "station_id": 2862},
            {"forecast_pilot": 1, "station_id": 1474, "station_ids": [1474]},
        ):
            with self.assertRaises(ConfigEntryError):
                await async_setup_entry(None, SimpleNamespace(data=data))

    async def test_location_entry_validation_cannot_be_bypassed(self):
        base = {
            "location_pilot": 1,
            "source_entity_id": "zone.home",
            "observation_override": None,
            "forecast_override": None,
        }
        for update in (
            {"location_pilot": True},
            {"source_entity_id": "zone.work"},
            {"source_entity_id": "sensor.temperature"},
            {"source_entity_id": "person."},
            {"source_entity_id": None},
            {"observation_override": True},
            {"observation_override": 2862},
            {"forecast_override": "1474"},
            {"forecast_override": 99999},
            {"station_ids": [1474]},
        ):
            with self.assertRaises(ConfigEntryError):
                await async_setup_entry(None, SimpleNamespace(data=base | update))
