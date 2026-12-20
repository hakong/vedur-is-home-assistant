"""Boot a tagged Vedur release, migrate in place, and verify backup restoration.

Use a fresh directory and the offline HA test image. Only weather responses are
synthetic; config entries, registries and Recorder are the actual HA services.
"""

import argparse
import asyncio
import json
import logging
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path
from shutil import copytree
from unittest.mock import AsyncMock, patch

from aiohttp.resolver import ThreadedResolver
from homeassistant import bootstrap, loader
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = Path("custom_components/vedur_is")
LEGACY_VERSION = "0.1.12"
LEGACY_STATION = {
    "station": 1474,
    "name": "Urridaholt",
    "type": "sj",
    "lat": 64.0711669922,
    "lon": -21.9106693268,
    "owner": "IMO",
}
HOME = "weather.rollback_home"
TEMPERATURE = "sensor.rollback_temperature"
FIRST, SECOND, RESTORED = "4.5", "7.25", "6.75"
MIGRATED = "8.75"
DASHBOARD = {
    "views": [
        {
            "title": "Weather",
            "cards": [
                {"type": "weather-forecast", "entity": HOME},
                {"type": "entity", "entity": TEMPERATURE},
            ],
        }
    ]
}


class OfflineResolver(ThreadedResolver):
    async def real_close(self):
        await self.close()


def registry_data(hass, entry):
    return {
        item.entity_id: {"unique_id": item.unique_id, "disabled_by": item.disabled_by}
        for item in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    }


def history(config, entity):
    db = config / "home-assistant_v2.db"
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        return [
            row[0]
            for row in conn.execute(
                "SELECT s.state FROM states s JOIN states_meta m ON m.metadata_id=s.metadata_id "
                "WHERE m.entity_id=? ORDER BY s.state_id",
                (entity,),
            )
        ]


async def start(config, *, with_sources=False):
    sys.path.insert(0, str(config))
    hass = HomeAssistant(str(config))
    loader.async_setup(hass)
    if with_sources:
        point = {"latitude": LEGACY_STATION["lat"], "longitude": LEGACY_STATION["lon"]}
        for source in ("person.weather_traveller", "device_tracker.route"):
            hass.states.async_set(source, "home", point)
    await bootstrap.async_from_config_dict(
        {
            "homeassistant": {
                "name": "Rollback drill",
                "country": "IS",
                "time_zone": "UTC",
                "unit_system": "metric",
                "latitude": LEGACY_STATION["lat"],
                "longitude": LEGACY_STATION["lon"],
            },
            "recorder": {"commit_interval": 0},
        },
        hass,
    )
    await hass.async_start()
    return hass


async def legacy(config, *, restore=False, extended=False):
    sys.path.insert(0, str(config))
    from custom_components.vedur_is.weather_coordinator import (
        VedurIsWeatherData,
        VedurIsWeatherDataUpdateCoordinator,
    )

    from custom_components.vedur_is import __file__ as used_component
    from custom_components.vedur_is.api import Observation, Station, VedurIsApiClient

    if Path(used_component).resolve().parent != (config / COMPONENT).resolve():
        raise RuntimeError(f"Not running the copied legacy component: {used_component}")
    station = Station.from_api(LEGACY_STATION)

    def sample(value):
        now = datetime.now(UTC)
        observation = Observation.from_api(
            {
                **LEGACY_STATION,
                "time": now.isoformat(),
                "t": float(value),
                "rh": 70,
                "p": 1013,
                "f": 3,
                "icon": "ClearSky",
            }
        )
        return VedurIsWeatherData(
            {1474: station}, {1474: observation}, {}, last_successful_update=now
        )

    with (
        patch.object(
            VedurIsWeatherDataUpdateCoordinator,
            "_async_update_data",
            AsyncMock(return_value=sample(RESTORED if restore else FIRST)),
        ),
        patch.object(
            VedurIsApiClient, "async_get_weather_alerts", AsyncMock(return_value=())
        ),
    ):
        hass = await start(config, with_sources=extended)
        try:
            registry = er.async_get(hass)
            if restore:
                entry = hass.config_entries.async_get_entry(
                    registry.async_get(HOME).config_entry_id
                )
                if entry.state is ConfigEntryState.NOT_LOADED:
                    await hass.config_entries.async_setup(entry.entry_id)
            else:
                entry = ConfigEntry(
                    version=1,
                    minor_version=1,
                    domain="vedur_is",
                    title="Icelandic Met Office Weather",
                    data={
                        "station_ids": [1474],
                        "stations": [station.as_storage_dict()],
                        "enable_home_weather": True,
                        "enable_person_weather": extended,
                        "enable_device_tracker_weather": extended,
                        **(
                            {"device_tracker_entity_ids": ["device_tracker.route"]}
                            if extended
                            else {}
                        ),
                    },
                    source="user",
                    options={},
                    unique_id=None,
                    discovery_keys={},
                    subentries_data={},
                )
                await hass.config_entries.async_add(entry)
                await hass.async_block_till_done()
                assert entry.state is ConfigEntryState.LOADED, (
                    entry.state,
                    entry.reason,
                )
                for domain, unique_id, desired in (
                    ("weather", "vedur_is_home_weather", HOME),
                    ("sensor", "vedur_is_home_weather_t", TEMPERATURE),
                ):
                    entity = registry.async_get_entity_id(domain, "vedur_is", unique_id)
                    assert entity is not None, (unique_id, registry_data(hass, entry))
                    registry.async_update_entity(entity, new_entity_id=desired)
                humidity = registry.async_get_entity_id(
                    "sensor", "vedur_is", "vedur_is_home_weather_rh"
                )
                registry.async_update_entity(
                    humidity, disabled_by=er.RegistryEntryDisabler.USER
                )
                if extended:
                    home = registry.async_get(HOME)
                    area = ar.async_get(hass).async_get_or_create("Testing")
                    dr.async_get(hass).async_update_device(
                        home.device_id, area_id=area.id, name_by_user="Outside weather"
                    )
                    registry.async_update_entity_options(
                        HOME, "weather", {"wind_speed_unit": "m/s"}
                    )
                    second = ConfigEntry(
                        version=1,
                        minor_version=1,
                        domain="vedur_is",
                        title="Second station",
                        data={
                            "station_ids": [31475],
                            "enable_home_weather": True,
                            "enable_person_weather": True,
                        },
                        source="user",
                        options={},
                        unique_id="stations:31475",
                        discovery_keys={},
                        subentries_data={},
                    )
                    await hass.config_entries.async_add(second)
                    assert second.state is ConfigEntryState.LOADED
                (config / "weather-dashboard.yaml").write_text(
                    json.dumps(DASHBOARD) + "\n"
                )
            await hass.async_block_till_done()
            assert entry.state is ConfigEntryState.LOADED, entry.state
            assert hass.states.get(TEMPERATURE).state == (
                RESTORED if restore else FIRST
            )
            weather = hass.states.get(HOME)
            # WeatherEntity can round its display; the sensor checks precision.
            expected = float(RESTORED if restore else FIRST)
            assert abs(weather.attributes["temperature"] - expected) <= 0.5, weather
            assert hass.states.get(HOME).state == "sunny"
            if not restore:
                entry.runtime_data.async_set_updated_data(sample(SECOND))
                await hass.async_block_till_done()
                assert hass.states.get(TEMPERATURE).state == SECOND
            return identity(hass, entry, config, extended=extended)
        finally:
            await hass.async_stop(force=True)


def identity(hass, entry, config, *, extended=False):
    registry = er.async_get(hass)
    device = dr.async_get(hass).async_get(registry.async_get(HOME).device_id)
    return {
        "entry_id": entry.entry_id,
        "data": dict(entry.data),
        "registry": (
            {
                eid: data
                for item in hass.config_entries.async_entries("vedur_is")
                for eid, data in registry_data(hass, item).items()
            }
            if extended
            else registry_data(hass, entry)
        ),
        "home_device": [device.id, device.area_id, device.name_by_user],
        "weather_options": dict(registry.async_get(HOME).options),
        "dashboard": json.loads((config / "weather-dashboard.yaml").read_text()),
    }


async def upgrade(config):
    sys.path.insert(0, str(config))
    from custom_components.vedur_is.api import OfficialApi, RainApi
    from custom_components.vedur_is.cap_api import CapApi
    from custom_components.vedur_is.directory import StationDirectory
    from custom_components.vedur_is.forecast_api import ForecastApi
    from custom_components.vedur_is.location import Coordinates
    from custom_components.vedur_is.rain import parse_precipitation
    from custom_components.vedur_is.temperature import parse_observations

    point = Coordinates(LEGACY_STATION["lat"], LEGACY_STATION["lon"])
    second = Coordinates(point.latitude + 0.01, point.longitude)
    now = datetime.now(UTC)
    forecast = {
        "today": [
            {
                "time": (
                    now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=i)
                ).isoformat(),
                "model": "ig",
                "temperature": 8,
                "windSpeed": 4,
                "icon": "Rain",
            }
            for i in range(4)
        ],
        "nextDays": [],
    }

    def observations(sid):
        return parse_observations(
            [
                {
                    "station": sid,
                    "time": now.isoformat(),
                    "t": float(MIGRATED),
                    "rh": 74,
                    "f": 4,
                }
            ],
            sid,
        )

    def rain(sid, end):
        return parse_precipitation(
            [
                {
                    "station": sid,
                    "time": end.isoformat(),
                    "count_measurements": 6,
                    "r": 0.2,
                }
            ],
            sid,
            end,
        )

    with (
        patch.object(
            OfficialApi,
            "catalogue",
            AsyncMock(return_value={("sj", 1474): point, ("sj", 31475): second}),
        ),
        patch.object(
            StationDirectory,
            "_website_forecasts",
            AsyncMock(
                return_value={1474: ("Urridaholt", point), 31475: ("Kauptun", second)}
            ),
        ),
        patch.object(OfficialApi, "observations", AsyncMock(side_effect=observations)),
        patch.object(ForecastApi, "fetch", AsyncMock(return_value=forecast)),
        patch.object(RainApi, "precipitation", AsyncMock(side_effect=rain)),
        patch.object(CapApi, "snapshot", AsyncMock(return_value=())),
    ):
        hass = await start(config, with_sources=True)
        try:
            async with asyncio.timeout(30):
                while (
                    not (state := hass.states.get(TEMPERATURE))
                    or state.state != MIGRATED
                ):
                    await asyncio.sleep(0.05)
            entries = hass.config_entries.async_entries("vedur_is")
            assert len(entries) == 3
            assert all(
                entry.version == 2 and entry.state is ConfigEntryState.LOADED
                for entry in entries
            )
            assert sorted(len(entry.subentries) for entry in entries) == [0, 1, 4]
            assert hass.states.get(HOME).state == "rainy"
            group = hass.config_entries.async_get_entry(
                er.async_get(hass).async_get(HOME).config_entry_id
            )
            assert await hass.config_entries.async_reload(group.entry_id)
            await hass.async_block_till_done()
            assert len(hass.config_entries.async_entries("vedur_is")) == 3
            return identity(hass, group, config, extended=True)
        finally:
            await hass.async_stop(force=True)


async def run_home_assistant(name, config):
    # The network-disabled container only has loopback; HA's default mDNS
    # resolver needs a multicast interface even with upstream data stubbed.
    with patch(
        "homeassistant.helpers.aiohttp_client._async_make_resolver",
        side_effect=lambda _hass: OfflineResolver(),
    ):
        if name == "upgrade":
            return await upgrade(config)
        return await legacy(config, restore=name == "restore", extended=True)


def phase(name, config):
    state = asyncio.run(run_home_assistant(name, config))
    return {
        **state,
        "temperature_history": history(config, TEMPERATURE),
        "weather_history": history(config, HOME),
    }


def drill(legacy_component, output):
    manifest = json.loads((legacy_component / "manifest.json").read_text())
    if (
        manifest.get("domain") != "vedur_is"
        or manifest.get("version") != LEGACY_VERSION
    ):
        raise ValueError(
            f"Use the unmodified Vedur v{LEGACY_VERSION} component archive"
        )
    output.mkdir(parents=True, exist_ok=False)
    config, backup, trial, restored = [
        output / name for name in ("original", "backup", "trial", "restored")
    ]
    copytree(legacy_component, config / COMPONENT)

    def launch(name, path):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "research.rollback_drill",
                "--phase",
                name,
                "--config",
                str(path),
            ],
            check=True,
        )
        return json.loads((path / "drill-result.json").read_text())

    original = launch("seed", config)
    copytree(config, backup)
    copytree(
        backup,
        trial,
        ignore=lambda path, _names: (
            {"vedur_is"} if Path(path).name == "custom_components" else set()
        ),
    )
    copytree(
        ROOT / COMPONENT,
        trial / COMPONENT,
        ignore=lambda _path, _names: {"__pycache__"},
    )
    upgraded = launch("upgrade", trial)
    copytree(backup, restored)
    restored_result = launch("restore", restored)
    for key in (
        "entry_id",
        "data",
        "registry",
        "dashboard",
        "weather_options",
        "home_device",
    ):
        assert original[key] == restored_result[key], key
    for key in ("entry_id", "dashboard", "weather_options", "home_device"):
        assert original[key] == upgraded[key], key
    for entity, meta in original["registry"].items():
        if meta["unique_id"].endswith("_r"):
            assert entity not in upgraded["registry"], entity
        else:
            assert entity in upgraded["registry"], entity
            assert meta["disabled_by"] == upgraded["registry"][entity]["disabled_by"], (
                entity
            )
    original_readings = original["temperature_history"]
    restored_readings = restored_result["temperature_history"]
    assert [value for value, _ in groupby(original_readings)] == [FIRST, SECOND], (
        original_readings
    )
    assert (
        upgraded["temperature_history"][: len(original_readings)] == original_readings
    )
    assert restored_readings[: len(original_readings)] == original_readings, (
        restored_readings
    )
    assert restored_readings[-1] == RESTORED, restored_readings
    assert MIGRATED in upgraded["temperature_history"], upgraded["temperature_history"]
    assert (
        "sunny" in original["weather_history"]
        and restored_result["weather_history"][: len(original["weather_history"])]
        == original["weather_history"]
    )
    return {
        "legacy_version": LEGACY_VERSION,
        "rewrite_migrated": True,
        "registry_entities_preserved": len(
            original["registry"].keys() & upgraded["registry"].keys()
        ),
        "retired_rain_entities": len(
            original["registry"].keys() - upgraded["registry"].keys()
        ),
        "dashboard_entity_ids": [HOME, TEMPERATURE],
        "restored_temperature_history": restored_result["temperature_history"],
        "preserved_weather_history_rows": len(original["weather_history"]),
    }


def main():
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-component", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--phase", choices=("seed", "upgrade", "restore"))
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    if args.phase and args.config:
        path = args.config.resolve()
        (path / "drill-result.json").write_text(
            json.dumps(phase(args.phase, path), indent=2) + "\n"
        )
    elif not args.phase and not args.config and args.legacy_component and args.output:
        result = drill(args.legacy_component.resolve(), args.output.resolve())
        text = json.dumps(result, indent=2) + "\n"
        (args.output / "summary.json").write_text(text)
        print(text, end="")
    else:
        parser.error("Use --legacy-component and --output for a new offline drill")


if __name__ == "__main__":
    main()
