"""Weather entities with a labelled forecast condition when needed."""

from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import CONF_ENABLE_DERIVED_FORECASTS, DOMAIN, WEATHER_GROUP_ID, WEBSITE_URL
from .forecast import DISPLAY_SOURCE, SOURCE, forecast_rows
from .stations import FIXED_FORECAST_STATIONS

PARALLEL_UPDATES = 0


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

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self._subscribe_changes(self.coordinator)

    def _subscribe_changes(self, source):
        self._last_forecast = self._forecast_snapshot()
        self._last_summary_setting = self._summaries_enabled
        self.async_on_remove(source.subscribe(self._changed))
        self.async_on_remove(self.entry.add_update_listener(self._options_changed))

    @property
    def _summaries_enabled(self):
        return self.entry.options.get(CONF_ENABLE_DERIVED_FORECASTS) is True

    @property
    def supported_features(self):
        features = WeatherEntityFeature.FORECAST_HOURLY
        if self._summaries_enabled:
            features |= (
                WeatherEntityFeature.FORECAST_DAILY
                | WeatherEntityFeature.FORECAST_TWICE_DAILY
            )
        return features

    @property
    def attribution(self):
        if self.supported_features & WeatherEntityFeature.FORECAST_DAILY:
            return (
                f"{self._attr_attribution} Daily icon: noon. "
                "Twice daily: noon and midnight snapshots."
            )
        return self._attr_attribution

    async def _options_changed(self, _hass, _entry):
        if self._summaries_enabled != self._last_summary_setting:
            self._last_summary_setting = self._summaries_enabled
            self._changed()

    def _forecast_snapshot(self):
        if coordinator := self.coordinator:
            view = coordinator.view
            if view.status in {"available", "retained"}:
                # The station outlook can change even when the chart hasn't.
                checked = view.last_checked_at if self._summaries_enabled else None
                return (
                    self._summaries_enabled, coordinator.station_id, view.points, checked
                )
        return (self._summaries_enabled,)

    async def _notify_changes(self):
        # A move or expiry may land while subscribers are receiving the old list.
        while True:
            snapshot = self._last_forecast
            await self.async_update_listeners(["hourly", "daily", "twice_daily"])
            if self._last_forecast == snapshot:
                return

    @callback
    def _changed(self):
        self.async_write_ha_state()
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

    async def async_forecast_daily(self):
        return await self._summary()

    async def async_forecast_twice_daily(self):
        return await self._summary(twice_daily=True)

    async def _summary(self, *, twice_daily=False):
        if not self._summaries_enabled or (coordinator := self.coordinator) is None:
            return None
        if coordinator.view.status not in {"available", "retained"}:
            return None
        outlook = await coordinator.api.station_outlook(coordinator.station_id)
        # A tracker may have moved or lost its forecast during the request.
        if (
            outlook is None
            or not self._summaries_enabled
            or self.coordinator is not coordinator
            or coordinator.view.status not in {"available", "retained"}
        ):
            return None
        return outlook.rows(coordinator.now(), twice_daily=twice_daily)


def current_condition(coordinator):
    if coordinator and (point := coordinator.view.condition_point):
        return point.condition.value, {
            "condition_source": DISPLAY_SOURCE,
            "condition_station_id": coordinator.station_id,
            "condition_time": point.time.isoformat(),
            "condition_raw": point.condition.raw,
        }
    return None, {}
