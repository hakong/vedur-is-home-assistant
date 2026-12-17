"""Exercise both Vedur domains from a fresh directory in offline Home Assistant."""

import argparse
import asyncio
import json
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from shutil import copytree
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from homeassistant.config_entries import ConfigEntryState

from .parallel_release import DOMAIN, LEGACY
from .rollback_drill import (
    LEGACY_STATION,
    TEMPERATURE,
    OfflineResolver,
    legacy,
    registry_data,
    start,
)


async def check(config):
    baseline = await legacy(config)
    sys.path.insert(0, str(config))
    from custom_components.vedur_is.weather_coordinator import (
        VedurIsWeatherData,
        VedurIsWeatherDataUpdateCoordinator,
    )
    from custom_components.vedur_is_parallel.api import OfficialApi, RainApi
    from custom_components.vedur_is_parallel.directory import StationDirectory
    from custom_components.vedur_is_parallel.forecast_api import ForecastApi
    from custom_components.vedur_is_parallel.location import (
        FORECASTS,
        OBSERVATIONS,
        Coordinates,
    )
    from custom_components.vedur_is_parallel.rain import (
        RAIN,
        RAIN_SOURCE,
        parse_precipitation,
    )
    from custom_components.vedur_is_parallel.temperature import parse_observations

    from custom_components.vedur_is.api import Observation, Station, VedurIsApiClient

    positions = {1474: Coordinates(64.07, -21.91), 1477: Coordinates(64.13, -21.94)}
    now = datetime.now(UTC)
    station = Station.from_api(LEGACY_STATION)
    old_data = VedurIsWeatherData(
        {1474: station},
        {
            1474: Observation.from_api(
                {"station": 1474, "time": now.isoformat(), "t": 4.5}
            )
        },
        {},
        last_successful_update=now,
    )

    def observations(sid):
        return parse_observations(
            [{"station": sid, "time": now.isoformat(), "t": 8.75}], sid
        )

    def rain(sid, end):
        return parse_precipitation(
            [
                {
                    "station": sid,
                    "time": end.isoformat(),
                    "r": 1.2 if sid == 1474 else None,
                    "count_measurements": 6,
                }
            ],
            sid,
            end,
        )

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
            for i in range(1, 5)
        ],
        "nextDays": [],
    }
    with (
        patch.object(
            VedurIsWeatherDataUpdateCoordinator,
            "_async_update_data",
            AsyncMock(return_value=old_data),
        ),
        patch.object(
            VedurIsApiClient, "async_get_weather_alerts", AsyncMock(return_value=())
        ),
        patch.object(
            OfficialApi,
            "catalogue",
            AsyncMock(
                return_value={("sj", sid): pos for sid, pos in positions.items()}
            ),
        ),
        patch.object(
            StationDirectory,
            "_website_forecasts",
            AsyncMock(return_value={1474: ("Urridaholt", positions[1474])}),
        ),
        patch.object(OfficialApi, "observations", AsyncMock(side_effect=observations)),
        patch.object(RainApi, "precipitation", AsyncMock(side_effect=rain)),
        patch.object(ForecastApi, "fetch", AsyncMock(return_value=forecast)),
    ):
        hass = await start(config)
        try:
            [old] = hass.config_entries.async_entries(LEGACY)
            assert old.state is ConfigEntryState.LOADED
            old_registry = registry_data(hass, old)
            assert set(old_registry) == set(baseline["registry"])
            flow = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": "user"}
            )
            form = await hass.config_entries.flow.async_configure(
                flow["flow_id"], {"next_step_id": "place_station"}
            )
            result = await hass.config_entries.flow.async_configure(
                form["flow_id"], {"station_ids": ["1474", "1477"]}
            )
            assert result["type"] == "create_entry", result["type"]
            await hass.async_block_till_done()
            [entry] = hass.config_entries.async_entries(DOMAIN)
            assert entry.state is ConfigEntryState.LOADED
            locations = entry.runtime_data.locations.values()
            location_count = len(locations)
            assert location_count == 2
            async with asyncio.timeout(10):
                while tasks := {
                    task
                    for runtime in locations
                    for task in runtime._work
                    if not task.done()
                }:
                    await asyncio.gather(*tasks)
                    await hass.async_block_till_done()
            new_registry = registry_data(hass, entry)
            assert not set(new_registry) & set(old_registry)
            states = {
                meta["unique_id"]: hass.states.get(eid)
                for eid, meta in new_registry.items()
            }
            temperature = states[f"location_station_1474_{OBSERVATIONS}_temperature"]
            assert float(temperature.state) == 8.75
            wet = states[f"location_station_1474_{RAIN}"]
            assert float(wet.state) == 1.2
            assert wet.attributes["source_product"] == RAIN_SOURCE
            assert states[f"location_station_1477_{RAIN}"].state == "unavailable"
            entity_id = states[f"location_station_1474_{FORECASTS}_hourly"].entity_id
            response = await hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity_id, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
            assert len(response[entity_id]["forecast"]) == 4
            assert registry_data(hass, old) == old_registry
            assert float(hass.states.get(TEMPERATURE).state) == 4.5
            assert await hass.config_entries.async_unload(entry.entry_id)
            assert old.state is ConfigEntryState.LOADED
            assert registry_data(hass, old) == old_registry
            return {
                "legacy_entities": len(old_registry),
                "parallel_entries": 1,
                "parallel_locations": location_count,
                "parallel_entities": len(new_registry),
            }
        finally:
            await hass.async_stop(force=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset", type=Path)
    parser.add_argument("legacy_component", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        config = Path(directory)
        copytree(args.legacy_component, config / "custom_components" / LEGACY)
        with ZipFile(args.asset) as archive:
            archive.extractall(config / "custom_components" / DOMAIN)
        with patch(
            "homeassistant.helpers.aiohttp_client._async_make_resolver",
            side_effect=lambda _hass: OfflineResolver(),
        ):
            print(json.dumps(asyncio.run(check(config)), indent=2))


if __name__ == "__main__":
    main()
