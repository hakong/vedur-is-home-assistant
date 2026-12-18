"""Capture a disposable HA pilot using live public IMO responses and no production config."""

import argparse
import asyncio
import base64
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from homeassistant import bootstrap, loader
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

ROOT = Path(__file__).resolve().parents[1]
STATION_LOCATIONS = {
    row["station_id"]: (row["latitude"], row["longitude"])
    for row in json.loads((ROOT / "research/stations.json").read_text())
    if row["official_active"]
}
MOVED_SOURCES = ("person.public_pilot", "device_tracker.public_pilot")


def now():
    return datetime.now(UTC).isoformat()


def log(file, event):
    file.write(json.dumps(event, default=str) + "\n")
    file.flush()


class EvidenceSession:
    """Record the application's actual reads, without a second provider request."""

    def __init__(self, session, file):
        self.session, self.file = session, file

    @asynccontextmanager
    async def get(self, url, **kwargs):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in {
            "api.vedur.is",
            "www.vedur.is",
        }:
            raise ValueError("Pilot allows only the two public IMO hosts")
        event = {"url": url, "started_utc": now(), "body_complete": False}
        body = bytearray()
        try:
            async with self.session.get(url, **kwargs) as response:
                event.update(url=str(response.url), status=response.status)

                async def capture(size):
                    async for chunk in response.content.iter_chunked(size):
                        body.extend(chunk)
                        yield chunk
                    event["body_complete"] = True

                yield SimpleNamespace(
                    status=response.status,
                    headers=response.headers,
                    content=SimpleNamespace(iter_chunked=capture),
                )
        except Exception as error:
            event["error"] = getattr(error, "reason", type(error).__name__)
            raise
        finally:
            # aiohttp may decompress the stream; these are the bytes seen by HA.
            log(
                self.file,
                {
                    **event,
                    "finished_utc": now(),
                    "decoded_body_b64": base64.b64encode(body).decode(),
                },
            )


async def create(hass, step, values):
    init = await hass.config_entries.flow.async_init(
        "vedur_is", context={"source": "user"}
    )
    form = await hass.config_entries.flow.async_configure(
        init["flow_id"], {"next_step_id": step}
    )
    result = await hass.config_entries.flow.async_configure(form["flow_id"], values)
    if result["type"] != "create_entry":
        raise RuntimeError(
            f"{step} setup failed: {result.get('errors', result['type'])}"
        )
    return result["result"]


def position(hass, source, station):
    lat, lon = STATION_LOCATIONS[station]
    hass.states.async_set(
        source,
        "not_home" if source != "zone.home" else "0",
        {
            "latitude": lat,
            "longitude": lon,
            "friendly_name": source,
        },
    )


async def sample(hass, entries, out):
    registry = er.async_get(hass)
    states, forecasts = {}, {}
    for entry in entries:
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            state = hass.states.get(entity.entity_id)
            states[entity.entity_id] = state.as_dict() if state else None
            if entity.domain != "weather":
                continue
            try:
                result = await hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": entity.entity_id, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
            except HomeAssistantError as error:
                forecasts[entity.entity_id] = {"service_error": str(error)}
            else:
                forecasts.update(result)
    log(out, {"recorded_utc": now(), "states": states, "forecasts": forecasts})


async def setup_entries(hass, cap_only):
    if cap_only:
        return [await create(hass, "alerts", {"language": "en"})]
    sources = ("zone.home", *MOVED_SOURCES)
    for source in sources:
        position(hass, source, 1474)
    weather = await create(
        hass, "place_station", {"station_ids": ["1474", "31475", "4380"]}
    )
    manager = hass.config_entries.subentries
    for source in sources:
        menu = await manager.async_init(
            (weather.entry_id, "location"), context={"source": "user"}
        )
        form = await manager.async_configure(
            menu["flow_id"], {"next_step_id": "place_location"}
        )
        result = await manager.async_configure(
            form["flow_id"], {"source_entity_id": source}
        )
        if result["type"] != "create_entry":
            raise RuntimeError(f"Could not add {source}")
    return [weather, await create(hass, "alerts", {"language": "en"})]


async def run(directory, duration, interval, *, cap_only=False):
    directory.mkdir(parents=True, exist_ok=False)
    with (
        TemporaryDirectory(prefix="vedur-live-pilot-") as temp,
        (directory / "provider.jsonl").open("x") as upstream,
        (directory / "home-assistant.jsonl").open("x") as out,
    ):
        Path(temp, "custom_components").symlink_to(
            ROOT / "custom_components", target_is_directory=True
        )
        hass = HomeAssistant(temp)
        loader.async_setup(hass)
        await bootstrap.async_from_config_dict(
            {
                "homeassistant": {
                    "name": "Vedur public-coordinate pilot",
                    "country": "IS",
                    "time_zone": "UTC",
                }
            },
            hass,
        )
        await hass.async_start()
        try:
            session = EvidenceSession(async_get_clientsession(hass), upstream)
            with (
                patch(
                    "custom_components.vedur_is.async_get_clientsession",
                    return_value=session,
                ),
                patch(
                    "custom_components.vedur_is.config_flow.async_get_clientsession",
                    return_value=session,
                ),
            ):
                entries = await setup_entries(hass, cap_only)
                await hass.async_block_till_done()
                if any(entry.state.value != "loaded" for entry in entries):
                    raise RuntimeError("One or more pilot entries did not load")
                start = hass.loop.time()
                moved = False
                while True:
                    await sample(hass, entries, out)
                    elapsed = hass.loop.time() - start
                    if elapsed >= duration:
                        break
                    await asyncio.sleep(min(interval, duration - elapsed))
                    if (
                        not cap_only
                        and not moved
                        and hass.loop.time() - start >= duration / 2
                    ):
                        position(hass, MOVED_SOURCES[0], 3471)
                        position(hass, MOVED_SOURCES[1], 1470)
                        log(
                            out,
                            {
                                "recorded_utc": now(),
                                "event": "moved_public_test_sources",
                            },
                        )
                        moved = True
        finally:
            await hass.async_stop(force=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--sample-every", type=int, default=15)
    parser.add_argument(
        "--cap-only", action="store_true", help="Load only the weather alert service"
    )
    args = parser.parse_args()
    if not 15 <= args.seconds <= 86400 or args.sample_every < (
        60 if args.seconds > 300 else 5
    ):
        parser.error(
            "Use a 15-second to 24-hour pilot; sample at least a minute apart for runs over five minutes"
        )
    asyncio.run(
        run(args.output, args.seconds, args.sample_every, cap_only=args.cap_only)
    )


if __name__ == "__main__":
    main()
