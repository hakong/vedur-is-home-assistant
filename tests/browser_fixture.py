"""Disposable HA browser fixture; synthetic clocks, public locations, no live API.

Run in the pinned HA image with /work read-only and /output ephemeral. Only
publish HA 8123 and control 8099 to host loopback. Never load production config.
"""

import argparse
import asyncio
import copy
import json
import os
import signal
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from aiohttp import web
from homeassistant import bootstrap
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components import onboarding
from homeassistant.helpers import entity_registry as er

from custom_components.vedur_is.location import FORECASTS, OBSERVATIONS
from tests.test_forecast import START
from tests.test_location_runtime import LocationRuntimeTests


async def run(*, setup_mode, components=None):
    output = Path("/output")
    fixture = LocationRuntimeTests()
    if components:
        fixture.components_dir = components
    original_bootstrap = bootstrap.async_from_config_dict

    async def bootstrap_browser(config, hass):
        # Generated test storage, not a copied production HA directory.
        storage = Path(hass.config.path(".storage"))
        storage.mkdir(exist_ok=True)
        (storage / "onboarding").write_text(
            json.dumps(
                {
                    "version": onboarding.STORAGE_VERSION,
                    "minor_version": 1,
                    "key": onboarding.STORAGE_KEY,
                    "data": {"done": list(onboarding.STEPS)},
                }
            )
        )
        if setup_mode:
            config["homeassistant"].update(latitude=64.07, longitude=-21.91)
        return await original_bootstrap(
            config
            | {
                "http": {},
                "frontend": {},
                "config": {},
                "diagnostics": {},
                "recorder": {},
                "lovelace": {
                    "mode": "storage",
                    "dashboards": {
                        "weather-test": {
                            "mode": "yaml",
                            "title": "Weather test",
                            "filename": "browser-dashboard.yaml",
                            "show_in_sidebar": True,
                        },
                    },
                },
            },
            hass,
        )

    with patch.object(bootstrap, "async_from_config_dict", bootstrap_browser):
        await fixture.asyncSetUp()
    hass = fixture.hass
    # Preserve fixture values, shift all timestamps explicitly for browser display.
    wall = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    fixture.wall = wall
    # Extend the captured two-row excerpt with explicitly synthetic hourly copies.
    # HA's frontend intentionally suppresses forecast lists with <=2 points.
    rows = fixture.forecasts[1470]["today"]
    rows.extend(
        {**copy.deepcopy(rows[-1]), "time": (START + timedelta(hours=h)).isoformat()}
        for h in range(3, 9)
    )
    for rows in fixture.observations.values():
        rows[0]["time"] = (wall - timedelta(minutes=10)).isoformat()
    fixture.synop_rows[0].update(
        time=(wall - timedelta(minutes=10)).isoformat(),
        created_time=(wall - timedelta(minutes=7)).isoformat(),
    )
    for forecast in fixture.forecasts.values():
        for rows in forecast.values():
            for row in rows:
                stamp = datetime.fromisoformat(row["time"])
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=UTC)
                row["time"] = (stamp + (wall - START)).isoformat()
    fixture.put("zone.home", state="0", friendly_name="Home")
    fixture.put("person.browser", friendly_name="Browser person")
    fixture.put("device_tracker.browser", friendly_name="Browser destination")
    entry = (
        None if setup_mode else await fixture.setup_location(forecast_override="1470")
    )
    dashboard = write_dashboard(fixture, entry) if entry else {}
    user = await hass.auth.async_create_user("Browser test", group_ids=[GROUP_ID_ADMIN])
    refresh = await hass.auth.async_create_refresh_token(
        user,
        client_id="http://127.0.0.1:8137/",
        access_token_expiration=timedelta(hours=24),
    )
    access = hass.auth.async_create_access_token(refresh)
    ready = {
        "access_token": access,
        "refresh_token": refresh.token,
        "token_type": "Bearer",
        "expires_in": 86400,
        "created_at": datetime.now(UTC).isoformat(),
        "hassUrl": "http://127.0.0.1:8137",
        "clientId": "http://127.0.0.1:8137/",
        "mode": "setup" if setup_mode else "dashboard",
        **dashboard,
    }
    stop = asyncio.Event()
    healthy_observations = copy.deepcopy(fixture.observations)
    healthy_forecasts = copy.deepcopy(fixture.forecasts)

    async def control(request):
        if request.headers.get("Authorization") != f"Bearer {access}":
            raise web.HTTPUnauthorized
        action = (await request.json())["scenario"]
        if action == "stop":
            stop.set()
        elif action == "entries":
            registry = er.async_get(hass)

            def entities(entry, subentry_id=None):
                return {
                    entity.unique_id: entity.entity_id
                    for entity in er.async_entries_for_config_entry(
                        registry, entry.entry_id
                    )
                    if entity.config_subentry_id == subentry_id
                }

            return web.json_response(
                [
                    {
                        "id": item.entry_id,
                        "state": item.state.value,
                        "data": dict(item.data),
                        "entities": entities(item),
                        "locations": [
                            {
                                "id": sub.subentry_id,
                                "data": dict(sub.data),
                                "entities": entities(item, sub.subentry_id),
                            }
                            for sub in item.subentries.values()
                        ],
                    }
                    for item in hass.config_entries.async_entries("vedur_is")
                ]
            )
        elif entry is None:
            raise web.HTTPBadRequest
        elif action == "healthy":
            fixture.observations = copy.deepcopy(healthy_observations)
            fixture.forecasts = copy.deepcopy(healthy_forecasts)
            # Recovery supplies new reports, not a rewind of the expiry clock.
            shift = fixture.wall - wall
            for rows in fixture.observations.values():
                rows[0]["time"] = (fixture.wall - timedelta(minutes=10)).isoformat()
            for forecast in fixture.forecasts.values():
                for rows in forecast.values():
                    for row in rows:
                        row["time"] = (
                            datetime.fromisoformat(row["time"]) + shift
                        ).isoformat()
            fixture.put("zone.home", state="0", friendly_name="Home")
            await fixture.settle()
            for product, sid in list(entry.runtime_data._leases):
                await fixture.refresh(entry, product, sid)
        elif action == "short_forecast":
            fixture.forecasts[1470]["today"] = fixture.forecasts[1470]["today"][:2]
            await fixture.refresh(entry, FORECASTS, 1470)
        elif action == "mixed_steps":
            rows = fixture.forecasts[1470]["today"][:2]
            last_hourly = datetime.fromisoformat(rows[-1]["time"])
            rows.extend(
                {
                    **rows[1],
                    "model": "ecm-is",
                    "time": (last_hourly + timedelta(hours=offset)).isoformat(),
                    "precipitation": 4,
                }
                for offset in (3, 9)
            )
            fixture.forecasts[1470]["today"] = rows
            await fixture.refresh(entry, FORECASTS, 1470)
        elif action == "rejected":
            fixture.observations[1474][0].update(rh=101, d=0, f=2, d_txt="Calm")
            await fixture.refresh(entry, OBSERVATIONS, 1474)
        elif action == "expired":
            fixture.wall += timedelta(hours=2)
            entry.runtime_data._publish()
        elif action == "missing":
            hass.states.async_set("zone.home", "unavailable")
        elif action == "reload":
            await hass.config_entries.async_reload(entry.entry_id)
        else:
            raise web.HTTPBadRequest
        await fixture.settle()
        return web.json_response(
            {
                "scenario": action,
                "requests": {
                    f"{product}:{sid}": count
                    for (product, sid), count in fixture.requests.items()
                },
            }
        )

    app = web.Application()
    app.router.add_post("/control", control)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8099).start()
    await hass.async_start()
    path = output / "session.json"
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w"
    ) as stream:
        json.dump(ready, stream)
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    print("Browser fixture ready (synthetic data; loopback ports only)", flush=True)
    try:
        await stop.wait()
    finally:
        path.unlink(missing_ok=True)
        await runner.cleanup()
        await fixture.asyncTearDown()


def write_dashboard(fixture, entry):
    hass = fixture.hass
    weather = fixture.entity(entry, f"{FORECASTS}_hourly").entity_id
    fields = [
        "temperature",
        "humidity",
        "dew_point",
        "wind_speed",
        "wind_gust",
        "wind_direction",
        "sea_level_pressure",
        "station_pressure",
    ]
    ids = {
        field: fixture.entity(entry, f"{OBSERVATIONS}_{field}").entity_id
        for field in fields
    }
    observation_status = fixture.selection(entry).entity_id
    forecast_status = fixture.selection(entry, FORECASTS).entity_id
    Path(hass.config.path("browser-dashboard.yaml")).write_text(
        json.dumps(
            {
                "title": "Synthetic weather acceptance",
                "views": [
                    {
                        "title": "Weather",
                        "path": "weather",
                        "cards": [
                            {
                                "type": "weather-forecast",
                                "entity": weather,
                                "forecast_type": "hourly",
                                "name": "Forecast only",
                                "show_current": False,
                                "show_forecast": True,
                            },
                            {
                                "type": "weather-forecast",
                                "entity": weather,
                                "forecast_type": "hourly",
                                "name": "Default current display",
                                "show_forecast": True,
                            },
                            {
                                "type": "entities",
                                "title": "Separate measurements",
                                "entities": list(ids.values()),
                            },
                            {
                                "type": "entities",
                                "title": "Selection diagnostics",
                                "entities": [observation_status, forecast_status],
                            },
                        ],
                    }
                ],
            }
        )
    )
    return {
        "weather": weather,
        "sensors": ids,
        "entry_id": entry.entry_id,
        "observation_status": observation_status,
        "forecast_status": forecast_status,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--setup", action="store_true", help="Start without Vedur entries")
    cli.add_argument("--components", type=Path, help="Use extracted release components")
    args = cli.parse_args()
    asyncio.run(run(setup_mode=args.setup, components=args.components))
