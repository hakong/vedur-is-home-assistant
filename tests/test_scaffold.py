"""Verify the research scaffold cannot silently replace a production entry."""

import unittest
from types import SimpleNamespace

try:
    from homeassistant.exceptions import ConfigEntryError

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
