"""HA-process station ownership; consumers share products, never individual fields."""

import asyncio
from dataclasses import dataclass
from time import time

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .cadence import ObservationCadence, valid_schedule
from .const import DOMAIN
from .coordinator import RequestGate, TemperatureCoordinator
from .daily_forecast import DAILY_FORECASTS, DailyForecastCache
from .directory import StationDirectory
from .forecast import ForecastCache
from .forecast_api import DailyForecastApi
from .forecast_coordinator import DailyForecastCoordinator, ForecastCoordinator
from .location import FORECASTS, OBSERVATIONS
from .rain import CURRENT_SECONDS as RAIN_CURRENT_SECONDS
from .rain import EXPIRE_SECONDS as RAIN_EXPIRE_SECONDS
from .rain import RAIN
from .rain_coordinator import RainCoordinator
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
    Gates and cached samples survive the final release with their original expiry.
    """

    def __init__(self, hass, observation_api, forecast_api, rain_api):
        self.hass = hass
        self.observation_api = observation_api
        self.directory = StationDirectory(observation_api)
        self.forecast_api = forecast_api
        self.rain_api = rain_api
        self._slots = {}
        self._gates = {}
        self._observation_states = {}
        self._cadences = {}
        self._store = Store(hass, 1, f"{DOMAIN}.reporting_intervals")
        self._store_lock = asyncio.Lock()
        self._schedules = None
        self._forecast_caches = {}
        self._daily_forecast_caches = {}
        self._closed = False
        self._shutdown_listener = hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_STOP, self._ha_stopping
        )

    def _task(self, coro, name):
        return self.hass.async_create_background_task(coro, name, eager_start=False)

    async def _load_schedules(self):
        async with self._store_lock:
            if self._schedules is not None:
                return
            try:
                data = await self._store.async_load()
            except (HomeAssistantError, OSError, ValueError):
                data = None
            now = time()
            self._schedules = (
                {
                    sid: record
                    for sid, record in data.items()
                    if valid_schedule(record, now)
                }
                if isinstance(data, dict)
                else {}
            )

    def _remember(self, station_id, record):
        if record:
            self._schedules[str(station_id)] = record
        else:
            self._schedules.pop(str(station_id), None)
        self._store.async_delay_save(lambda: self._schedules.copy(), 30)

    async def acquire(self, product, station_id):
        if (
            product not in {OBSERVATIONS, FORECASTS, RAIN, DAILY_FORECASTS}
            or type(station_id) is not int
            or station_id <= 0
        ):
            raise ValueError("Invalid station/product")
        if product == OBSERVATIONS and self._schedules is None:
            await self._load_schedules()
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
                elif product == DAILY_FORECASTS:
                    cache = self._daily_forecast_caches.get(station_id)
                    if cache is None:
                        cache = self._daily_forecast_caches[station_id] = (
                            DailyForecastCache(station_id)
                        )
                    coordinator = DailyForecastCoordinator(
                        self.hass, DailyForecastApi(self.forecast_api.http), gate, cache
                    )
                elif product != FORECASTS:
                    states = self._observation_states.get(key)
                    if states is None:
                        states = self._observation_states[key] = {
                            field: MeasurementState() for field in FIELDS
                        }
                    coordinator = TemperatureCoordinator(
                        self.hass,
                        station_id,
                        self.observation_api.observations,
                        gate,
                        states,
                    )
                    coordinator.cadence = self._cadences.setdefault(
                        key,
                        ObservationCadence(
                            self._schedules.get(str(station_id)),
                            lambda record: self._remember(station_id, record),
                        ),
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
