"""Keep the locations of one config entry independently managed."""

import asyncio
import logging

from .const import LOCATION_SUBENTRY
from .location_runtime import LocationRuntime, validate_entry

_LOGGER = logging.getLogger(__name__)


class LocationGroup:
    def __init__(self, hass, entry, pool):
        self.hass, self.entry, self.pool = hass, entry, pool
        self.locations = {}
        self._adders = []
        self._lock = asyncio.Lock()
        self._stopped = False

    def add_platform(self, add_location):
        for runtime in self.locations.values():
            add_location(runtime)
        self._adders.append(add_location)

    async def sync(self, _hass, entry):
        async with self._lock:
            if self._stopped:
                return
            for sid in self.locations.keys() - entry.subentries.keys():
                await self.locations.pop(sid).stop()
            for subentry in entry.get_subentries_of_type(LOCATION_SUBENTRY):
                sid = subentry.subentry_id
                if (runtime := self.locations.get(sid)) is not None:
                    if not runtime.fixed:
                        runtime.apply_station_overrides()
                    continue
                if subentry.data.get("place") != 1 or not validate_entry(subentry.data):
                    _LOGGER.error("Ignoring invalid Vedur weather location %s", sid)
                    continue
                runtime = LocationRuntime(self.hass, entry, self.pool, subentry)
                try:
                    await runtime.start()
                except BaseException:
                    await runtime.stop()
                    raise
                if sid not in entry.subentries:
                    await runtime.stop()
                    continue
                self.locations[sid] = runtime
                for add_location in self._adders:
                    add_location(runtime)

    async def _stop(self):
        self._stopped = True
        self._adders.clear()
        await asyncio.gather(*(runtime.stop() for runtime in self.locations.values()))
        self.locations.clear()

    async def stop(self):
        async with self._lock:
            await self._stop()

    async def unload(self, platforms):
        async with self._lock:
            if not await self.hass.config_entries.async_unload_platforms(
                self.entry, platforms
            ):
                return False
            await self._stop()
            return True
