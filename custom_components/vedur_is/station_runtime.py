"""HA-process station ownership; consumers share products, never individual fields."""

import asyncio
from dataclasses import dataclass

from homeassistant.const import EVENT_HOMEASSISTANT_STOP

from .coordinator import RequestGate, TemperatureCoordinator
from .forecast import ForecastCache
from .forecast_coordinator import ForecastCoordinator
from .location import FORECASTS, OBSERVATIONS
from .rain import CURRENT_SECONDS as RAIN_CURRENT_SECONDS
from .rain import EXPIRE_SECONDS as RAIN_EXPIRE_SECONDS
from .rain import RAIN
from .rain_coordinator import RainCoordinator
from .stations import (
    FIXED_FORECAST_STATIONS,
    PILOT_STATIONS,
    RAIN_STATIONS,
    SYNOP_STATIONS,
)
from .synop import SYNOP
from .temperature import FIELDS, MeasurementState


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
    Gates and freshness history survive the final release. Only completed-hour
    rain can be reused without a new fetch, with its original expiry unchanged.
    """

    def __init__(self, hass, observation_api, forecast_api, rain_api):
        self.hass = hass
        self.observation_api = observation_api
        self.forecast_api = forecast_api
        self.rain_api = rain_api
        self._slots = {}
        self._gates = {}
        self._observation_states = {}
        self._forecast_caches = {}
        self._closed = False
        self._shutdown_listener = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )

    def _task(self, coro, name):
        return self.hass.async_create_background_task(coro, name, eager_start=False)

    async def acquire(self, product, station_id):
        catalogue = {
            OBSERVATIONS: PILOT_STATIONS,
            FORECASTS: FIXED_FORECAST_STATIONS,
            SYNOP: SYNOP_STATIONS,
            RAIN: RAIN_STATIONS,
        }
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
                if product == RAIN:
                    states = self._observation_states.get(key)
                    if states is None:
                        states = self._observation_states[key] = {
                            "precipitation": MeasurementState(
                                current_seconds=RAIN_CURRENT_SECONDS,
                                expire_seconds=RAIN_EXPIRE_SECONDS,
                            )
                        }
                    coordinator = RainCoordinator(
                        self.hass, station_id, self.rain_api, gate, states
                    )
                elif product != FORECASTS:
                    is_synop = product == SYNOP
                    fields = ("condition",) if is_synop else FIELDS
                    states = self._observation_states.get(key)
                    if states is None:
                        states = self._observation_states[key] = {
                            field: MeasurementState() for field in fields
                        }
                    coordinator = TemperatureCoordinator(
                        self.hass,
                        station_id,
                        self.observation_api.present_weather
                        if is_synop
                        else self.observation_api.observations,
                        gate,
                        states,
                        "condition" if is_synop else "temperature",
                    )
                else:
                    cache = self._forecast_caches.get(station_id)
                    if cache is None:
                        cache = self._forecast_caches[station_id] = ForecastCache(
                            station_id
                        )
                    coordinator = ForecastCoordinator(
                        self.hass, self.forecast_api, gate, cache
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
            if key[0] == FORECASTS:
                self._forecast_caches[key[1]].discard_response()
            elif key[0] != RAIN:
                for state in self._observation_states[key].values():
                    state.discard_response()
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
