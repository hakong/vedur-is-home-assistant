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

from .parallel_ha import STATIONS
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
    from custom_components.vedur_is_parallel import stations as catalogue
    from custom_components.vedur_is_parallel.api import OfficialApi, RainApi
    from custom_components.vedur_is_parallel.forecast_api import ForecastApi
    from custom_components.vedur_is_parallel.rain import parse_precipitation
    from custom_components.vedur_is_parallel.temperature import parse_observations

    from custom_components.vedur_is.api import Observation, Station, VedurIsApiClient

    fixed = getattr(catalogue, "FIXED_FORECAST_STATIONS", catalogue.FORECAST_STATIONS)
    configured = STATIONS | {
        "forecast": tuple(sid for sid in STATIONS["temperature"] if sid in fixed)
    }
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

    def metadata(sid):
        return {**LEGACY_STATION, "station": sid, "name": f"Station {sid}"}

    def observations(sid):
        return parse_observations(
            [{"station": sid, "time": now.isoformat(), "t": 8.75}], sid
        )

    def rain(sid, end):
        return parse_precipitation(
            [
                {
                    "station": sid,
                    "observationTime": (end - timedelta(minutes=i * 10)).isoformat(),
                    "precipitation": 0.2,
                }
                for i in range(6)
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
        patch.object(OfficialApi, "station", AsyncMock(side_effect=metadata)),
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
            for kind, stations in configured.items():
                for sid in stations:
                    flow = await hass.config_entries.flow.async_init(
                        DOMAIN, context={"source": "user"}
                    )
                    form = await hass.config_entries.flow.async_configure(
                        flow["flow_id"], {"next_step_id": kind}
                    )
                    result = await hass.config_entries.flow.async_configure(
                        form["flow_id"], {"station_id": str(sid)}
                    )
                    assert result["type"] == "create_entry"
            await hass.async_block_till_done()
            entries = hass.config_entries.async_entries(DOMAIN)
            assert len(entries) == sum(map(len, configured.values()))
            assert all(entry.state is ConfigEntryState.LOADED for entry in entries)
            new_registry = {}
            for entry in entries:
                new_registry.update(registry_data(hass, entry))
            assert not set(new_registry) & set(old_registry)
            values = {
                meta["unique_id"]: hass.states.get(entity).state
                for entity, meta in new_registry.items()
            }
            assert float(values["pilot_1474_official_aws_10min_temperature"]) == 8.75
            assert float(values["rain_1474_hourly_precipitation"]) == 1.2
            for sid in configured["forecast"]:
                assert values[f"{sid}_gottvedur_highchart_status"] == "available"
            assert registry_data(hass, old) == old_registry
            assert float(hass.states.get(TEMPERATURE).state) == 4.5
            for entry in entries:
                assert await hass.config_entries.async_unload(entry.entry_id)
            assert old.state is ConfigEntryState.LOADED
            assert registry_data(hass, old) == old_registry
            return {
                "legacy_entities": len(old_registry),
                "parallel_entries": len(entries),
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
