"""Weather entities with a labelled forecast condition when needed."""

import asyncio

from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import CONF_DAILY_FORECAST, DOMAIN, WEATHER_GROUP_ID, WEBSITE_URL
from .daily_forecast import DAILY_FORECASTS, daily_forecast_rows
from .forecast import DISPLAY_SOURCE, SOURCE, forecast_rows
from .stations import FIXED_FORECAST_STATIONS

PARALLEL_UPDATES = 0
FORECAST_FEATURES = WeatherEntityFeature.FORECAST_HOURLY


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(WEATHER_GROUP_ID) == 1:
        from .location_entity import PlaceWeather

        entry.runtime_data.add_platform(
            lambda runtime: async_add_entities(
                [PlaceWeather(runtime)], config_subentry_id=runtime.subentry.subentry_id
            )
        )
        return
    if entry.data.get("place") == 1 or entry.data.get("location_pilot") == 1:
        from .location_entity import LocationForecast, PlaceWeather

        cls = PlaceWeather if entry.data.get("place") == 1 else LocationForecast
        async_add_entities([cls(entry.runtime_data)])
        return
    async_add_entities([StationForecast(entry)])


class StationForecast(WeatherEntity):
    _attr_has_entity_name = True
    _attr_name = "Hourly forecast"
    _attr_should_poll = False
    _attr_supported_features = FORECAST_FEATURES
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_precipitation_unit = UnitOfLength.MILLIMETERS
    _attr_attribution = (
        "Forecasts from the Icelandic Met Office (vedur.is). "
        "The condition is forecast; current observations are separate. "
        "Unofficial integration."
    )

    def __init__(self, entry):
        self.entry = entry
        self.coordinator = entry.runtime_data
        sid = self.coordinator.station_id
        self._attr_unique_id = f"{sid}_{SOURCE}_hourly"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"forecast_{sid}")},
            name=FIXED_FORECAST_STATIONS[sid],
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Icelandic Met Office",
            model="Forecast location (not an observation instrument)",
            configuration_url=f"{WEBSITE_URL}/en/vedur/spar/{sid}/",
        )
        self._notify_task = None
        self._init_daily()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._last_forecast = self._forecast_snapshot()
        self.async_on_remove(self.coordinator.subscribe(self._changed))
        self._start_daily()

    def _forecast_snapshot(self):
        if coordinator := self.coordinator:
            view = coordinator.view
            if view.status in {"available", "retained"}:
                return coordinator.station_id, view.points
        return None

    async def _notify_changes(self):
        # A move or expiry may land while subscribers are receiving the old list.
        while True:
            snapshot = self._last_forecast
            await self.async_update_listeners(["hourly"])
            if self._last_forecast == snapshot:
                return

    @callback
    def _changed(self):
        self.async_write_ha_state()
        self._sync_daily()
        snapshot = self._forecast_snapshot()
        if snapshot == self._last_forecast:
            return
        self._last_forecast = snapshot
        if self._notify_task is None or self._notify_task.done():
            self._notify_task = self.entry.async_create_background_task(
                self.hass,
                self._notify_changes(),
                "Vedur forecast listeners",
            )

    async def async_will_remove_from_hass(self):
        if self._notify_task and not self._notify_task.done():
            self._notify_task.cancel()
        await self._stop_daily()
        await super().async_will_remove_from_hass()

    @property
    def available(self):
        return self.coordinator.view.status in {"available", "retained"}

    def _condition(self):
        return current_condition(self.coordinator)

    @property
    def condition(self):
        return self._condition()[0]

    @property
    def extra_state_attributes(self):
        return {**self.coordinator.attributes, **self._condition()[1]}

    async def async_forecast_hourly(self):
        coordinator = self.coordinator
        if coordinator is None:
            return None
        view = coordinator.view
        if view.status not in {"available", "retained"}:
            return None
        # HA has no mixed-step forecast type. Preserve Vedur's actual times.
        return forecast_rows(view.points, native=True)

    @property
    def supported_features(self):
        if self.entry.options.get(CONF_DAILY_FORECAST) is True:
            return (
                FORECAST_FEATURES
                | WeatherEntityFeature.FORECAST_DAILY
                | WeatherEntityFeature.FORECAST_TWICE_DAILY
            )
        return FORECAST_FEATURES

    @property
    def attribution(self):
        if self.supported_features & WeatherEntityFeature.FORECAST_DAILY:
            return (
                f"{self._attr_attribution} Daily icon: noon. "
                "Twice daily: noon and midnight snapshots (UTC)."
            )
        return self._attr_attribution

    def _init_daily(self):
        self._daily_lease = self._daily_unsubscribe = None
        self._daily_task = self._daily_notify_task = None
        self._daily_target = self._last_daily = None
        self._daily_stopped = False

    def _start_daily(self):
        self._daily_enabled = self.entry.options.get(CONF_DAILY_FORECAST) is True
        self.async_on_remove(
            self.entry.add_update_listener(self._daily_options_changed)
        )
        self._sync_daily()

    async def _daily_options_changed(self, _hass, _entry):
        # ConfigEntry update listeners also run for subentry changes.
        enabled = self.entry.options.get(CONF_DAILY_FORECAST) is True
        if enabled == self._daily_enabled:
            return
        self._daily_enabled = enabled
        self._sync_daily()
        self.async_write_ha_state()

    def _daily_station(self):
        if (
            not self._daily_stopped
            and self.supported_features & WeatherEntityFeature.FORECAST_DAILY
            and (coordinator := self.coordinator) is not None
        ):
            return coordinator.station_id
        return None

    @callback
    def _sync_daily(self):
        target = self._daily_station()
        if target == self._daily_target:
            return
        self._daily_target = target
        # Immediately invalidate a moved location's old station forecast.
        self._daily_changed()
        if self._daily_task is None or self._daily_task.done():
            self._daily_task = self.entry.async_create_background_task(
                self.hass, self._follow_daily_station(), "Vedur daily forecast station"
            )

    async def _release_daily(self):
        if self._daily_unsubscribe is not None:
            self._daily_unsubscribe()
            self._daily_unsubscribe = None
        lease, self._daily_lease = self._daily_lease, None
        if lease is not None:
            await lease.release()

    async def _follow_daily_station(self):
        from . import station_runtime

        # A request may finish after the location moves or the option is disabled.
        # Never publish its results for the new location. The pool owns teardown.
        while not self._daily_stopped:
            target = self._daily_target
            await self._release_daily()
            if target is not None and target == self._daily_target:
                self._daily_lease = await station_runtime(self.hass).acquire(
                    DAILY_FORECASTS, target
                )
                if target == self._daily_target and not self._daily_stopped:
                    self._daily_unsubscribe = self._daily_lease.coordinator.subscribe(
                        self._daily_changed
                    )
                    self._daily_changed()
            if target == self._daily_target:
                return

    def _daily_snapshot(self):
        if (lease := self._daily_lease) is not None:
            coordinator = lease.coordinator
            if coordinator.station_id == self._daily_station():
                view = coordinator.view
                if view.status in {"available", "retained"}:
                    return coordinator.station_id, view.points, view.snapshots
        return None

    @callback
    def _daily_changed(self):
        snapshot = self._daily_snapshot()
        if snapshot == self._last_daily:
            return
        self._last_daily = snapshot
        if self._daily_notify_task is None or self._daily_notify_task.done():
            self._daily_notify_task = self.entry.async_create_background_task(
                self.hass, self._notify_daily_changes(), "Vedur daily forecast listeners"
            )

    async def _notify_daily_changes(self):
        while True:
            snapshot = self._last_daily
            await self.async_update_listeners(["daily", "twice_daily"])
            if snapshot == self._last_daily:
                return

    async def _stop_daily(self):
        self._daily_stopped = True
        tasks = [
            task for task in (self._daily_task, self._daily_notify_task)
            if task is not None and not task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self._release_daily()

    async def async_forecast_daily(self):
        if snapshot := self._daily_snapshot():
            return daily_forecast_rows(snapshot[1], native=True)
        return None

    async def async_forecast_twice_daily(self):
        if snapshot := self._daily_snapshot():
            return daily_forecast_rows(snapshot[2], native=True)
        return None


def current_condition(coordinator):
    if coordinator and (point := coordinator.view.condition_point):
        return point.condition.value, {
            "condition_source": DISPLAY_SOURCE,
            "condition_station_id": coordinator.station_id,
            "condition_time": point.time.isoformat(),
            "condition_raw": point.condition.raw,
        }
    return None, {}
