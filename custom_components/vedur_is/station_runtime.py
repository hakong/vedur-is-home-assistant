"""HA-process station ownership; consumers share products, never individual fields."""

import asyncio
from dataclasses import dataclass

from homeassistant.const import EVENT_HOMEASSISTANT_STOP

from .coordinator import RequestGate, TemperatureCoordinator
from .forecast_coordinator import ForecastCoordinator
from .location import FORECASTS, OBSERVATIONS
from .stations import FORECAST_STATIONS, PILOT_STATIONS


@dataclass
class _Slot:
    coordinator: TemperatureCoordinator | ForecastCoordinator
    users: int = 0
    starting: asyncio.Task | None = None
    closing: asyncio.Task | None = None


class StationLease:
    """A single consumer's ownership; releasing twice is harmless."""

    def __init__(self, pool, key, slot):
        self.coordinator = slot.coordinator
        self._pool, self._key, self._slot = pool, key, slot
        self._released = False

    async def release(self):
        if self._released:
            return
        self._released = True
        await self._pool._release(self._key, self._slot)


class StationRuntime:
    """One coordinator per reviewed (product, station), independent of entry life.

    All mutation happens on HA's event loop. Startup and teardown tasks belong to
    this pool, not to the first config entry, which may unload while others remain.
    Only request gates survive the final release; measurements are not restored.
    """

    def __init__(self, hass, observation_api, forecast_api):
        self.hass = hass
        self.observation_api = observation_api
        self.forecast_api = forecast_api
        self._slots = {}
        self._gates = {}
        self._closed = False
        self._shutdown_listener = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )

    def _task(self, coro, name):
        return self.hass.async_create_background_task(coro, name, eager_start=False)

    async def acquire(self, product, station_id):
        catalogue = {OBSERVATIONS: PILOT_STATIONS, FORECASTS: FORECAST_STATIONS}
        if (
            product not in catalogue
            or type(station_id) is not int
            or station_id not in catalogue[product]
        ):
            raise ValueError("Unreviewed station/product")
        key = (product, station_id)
        while True:
            if self._closed:
                raise RuntimeError("Station runtime is stopped")
            slot = self._slots.get(key)
            if slot and slot.closing:
                # A replacement must not overlap the previous request/teardown.
                await asyncio.shield(slot.closing)
                continue
            if slot is None:
                gate = self._gates.setdefault(key, RequestGate())
                coordinator = (
                    TemperatureCoordinator(
                        self.hass, station_id, self.observation_api, gate
                    )
                    if product == OBSERVATIONS
                    else ForecastCoordinator(
                        self.hass, station_id, self.forecast_api, gate
                    )
                )
                slot = self._slots[key] = _Slot(coordinator)
                slot.starting = self._task(
                    coordinator.start(), "Vedur shared station start"
                )
            slot.users += 1
            lease = StationLease(self, key, slot)
            try:
                await asyncio.shield(slot.starting)
                if self._closed:
                    raise RuntimeError("Station runtime is stopped")
                return lease
            except BaseException:
                await lease.release()
                raise

    async def _release(self, key, slot):
        slot.users -= 1
        if slot.users == 0:
            if slot.closing is None:
                slot.closing = self._task(
                    self._close(key, slot), "Vedur shared station stop"
                )
            # Cancellation of an unloading consumer must not orphan the poller.
            await asyncio.shield(slot.closing)

    async def _close(self, key, slot):
        try:
            if not slot.starting.done():
                slot.starting.cancel()
            await asyncio.gather(slot.starting, return_exceptions=True)
            await slot.coordinator.stop()
        finally:
            if self._slots.get(key) is slot:
                del self._slots[key]

    async def _ha_stopping(self, _event):
        self._shutdown_listener = None
        await self.stop()

    async def stop(self):
        self._closed = True
        if self._shutdown_listener:
            self._shutdown_listener()
            self._shutdown_listener = None
        tasks = []
        for key, slot in tuple(self._slots.items()):
            if slot.closing is None:
                slot.closing = self._task(
                    self._close(key, slot), "Vedur shared station stop"
                )
            tasks.append(slot.closing)
        if tasks:
            await asyncio.shield(asyncio.gather(*tasks))
