"""Forecast-only weather entity: no invented current measurements or conditions."""

from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, WEBSITE_URL
from .forecast import SOURCE
from .stations import FIXED_FORECAST_STATIONS

PARALLEL_UPDATES = 0


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("place") == 1 or entry.data.get("location_pilot") == 1:
        from .location_entity import LocationForecast, PlaceWeather

        cls = PlaceWeather if entry.data.get("place") == 1 else LocationForecast
        async_add_entities([cls(entry)])
        return
    async_add_entities([StationForecast(entry)])


class StationForecast(WeatherEntity):
    _attr_has_entity_name = True
    _attr_name = "Hourly forecast"
    _attr_should_poll = False
    _attr_supported_features = WeatherEntityFeature.FORECAST_HOURLY
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_pressure_unit = UnitOfPressure.HPA
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_native_precipitation_unit = UnitOfLength.MILLIMETERS
    _attr_attribution = (
        "Forecasts from the Icelandic Met Office (vedur.is). "
        "Forecast-only: current observations are separate. Unofficial integration."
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
        self.async_on_remove(self.coordinator.subscribe(self._changed))

    @callback
    def _changed(self):
        self.async_write_ha_state()
        if self._notify_task is None or self._notify_task.done():
            self._notify_task = self.entry.async_create_background_task(
                self.hass,
                self.async_update_listeners(["hourly"]),
                "Vedur forecast listeners",
            )

    async def async_will_remove_from_hass(self):
        if self._notify_task and not self._notify_task.done():
            self._notify_task.cancel()
        await super().async_will_remove_from_hass()

    @property
    def available(self):
        return self.coordinator.view.status in {"available", "retained"}

    @property
    def extra_state_attributes(self):
        return self.coordinator.attributes

    async def async_forecast_hourly(self):
        coordinator = self.coordinator
        if coordinator is None or coordinator.view.status not in {
            "available",
            "retained",
        }:
            return None
        forecasts = []
        for point in coordinator.view.hourly_points:
            row = {"datetime": point.time.isoformat()}
            for field, key in (
                ("temperature", "native_temperature"),
                ("dew_point", "native_dew_point"),
                ("humidity", "humidity"),
                ("pressure", "native_pressure"),
                ("wind_speed", "native_wind_speed"),
                ("wind_direction", "wind_bearing"),
                ("condition", "condition"),
                ("precipitation", "native_precipitation"),
            ):
                if (value := getattr(point, field).value) is not None:
                    row[key] = value
            forecasts.append(row)
        return forecasts
