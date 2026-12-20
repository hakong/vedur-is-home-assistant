"""Measured sensors and weather for fixed and moving locations."""

from datetime import UTC, datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.components.weather import WeatherEntity, WeatherEntityFeature
from homeassistant.const import EntityCategory, UnitOfPrecipitationDepth
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .forecast import CONDITIONS as FORECAST_CONDITIONS
from .location import FORECASTS, OBSERVATIONS
from .rain import RAIN
from .sensor import ATTRIBUTION, PERIODS, VALUE_TYPES, quality_attributes
from .temperature import FIELDS
from .weather import StationForecast, current_condition


def device_info(location):
    return DeviceInfo(
        identifiers={location.device_identifier},
        name=location.settings.title,
        entry_type=DeviceEntryType.SERVICE,
        model=location.device_model,
        manufacturer=location.station_owner(location.fixed) if location.fixed else None,
    )


class LocationObservation(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, location, field):
        self.location = location
        self.field = field
        self._attr_translation_key = field
        self._attr_unique_id = (
            f"location_{self.location.identity}_{OBSERVATIONS}_{field}"
        )
        self._attr_device_info = device_info(location)
        device_class, unit, precision = VALUE_TYPES[field]
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision
        if self.location.fixed:
            self._attr_state_class = (
                SensorStateClass.MEASUREMENT_ANGLE
                if field == "wind_direction"
                else SensorStateClass.MEASUREMENT
            )
        if self.location.discovered and field == "station_pressure":
            self._attr_entity_registry_enabled_default = False
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.location.subscribe(self.async_write_ha_state))

    @property
    def available(self):
        if c := self.location.coordinator(OBSERVATIONS):
            return c.states[self.field].status(c.now(), c.monotonic()) in {
                "current",
                "retained",
                "missing",
                "quality_rejected",
            }
        return False

    @property
    def native_value(self):
        if c := self.location.coordinator(OBSERVATIONS):
            state = c.states[self.field]
            if state.sample and state.status(c.now(), c.monotonic()) in {
                "current",
                "retained",
            }:
                return state.sample.value
        return None

    @property
    def extra_state_attributes(self):
        attrs = self.location.attributes(OBSERVATIONS)
        if c := self.location.coordinator(OBSERVATIONS):
            state = c.states[self.field]
            sample = state.sample
            attrs.update(
                data_kind="observation",
                source_field=FIELDS[self.field],
                native_unit_of_measurement=VALUE_TYPES[self.field][1],
                data_status=state.status(c.now(), c.monotonic()),
                latest_result=state.latest_result,
                observation_time=sample.time.isoformat() if sample else None,
                expires_at=datetime.fromtimestamp(sample.expires_at, UTC).isoformat()
                if sample
                else None,
                timestamp_ahead_seconds=sample.timestamp_ahead_seconds
                if sample
                else None,
                station_reporting_interval_seconds=c.cadence.interval
                if c.cadence
                else None,
                **PERIODS[self.field],
                **quality_attributes(state),
            )
        return attrs


class LocationStatus(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, location, product):
        self.location, self.product = location, product
        self._attr_name = (
            "Observation selection" if product == OBSERVATIONS else "Forecast selection"
        )
        self._attr_unique_id = f"location_{self.location.identity}_{product}_selection"
        self._attr_device_info = device_info(location)
        if self.location.discovered and product == FORECASTS:
            self._attr_entity_registry_enabled_default = False

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.location.subscribe(self.async_write_ha_state))

    @property
    def native_value(self):
        return self.location.attributes(self.product)["selection_reason"]

    @property
    def extra_state_attributes(self):
        attrs = self.location.attributes(self.product)
        # There may be no usable selected station. Keep the reasons/times for
        # each owned candidate visible here, without publishing expired values.
        details = attrs["candidate_details"] = {}
        for (product, sid), lease in self.location._leases.items():
            if product != self.product:
                continue
            c = lease.coordinator
            if product == FORECASTS:
                details[str(sid)] = c.attributes
                continue
            fields = {
                field: {
                    "source_field": FIELDS[field],
                    "native_unit_of_measurement": VALUE_TYPES[field][1],
                    "status": state.status(c.now(), c.monotonic()),
                    "latest_result": state.latest_result,
                    "observation_time": state.sample.time.isoformat()
                    if state.sample
                    else None,
                    "expires_at": datetime.fromtimestamp(
                        state.sample.expires_at, UTC
                    ).isoformat()
                    if state.sample
                    else None,
                    **quality_attributes(state),
                }
                for field, state in c.states.items()
            }
            details[str(sid)] = {"field_statuses": fields}
            if c.cadence is not None:
                details[str(sid)]["reporting_interval_seconds"] = c.cadence.interval
            if sid == attrs["station_id"]:
                attrs["field_statuses"] = fields
        return attrs


class LocationForecast(StationForecast):
    def __init__(self, location):
        self.entry = location.entry
        self.location = location
        self._attr_unique_id = f"location_{self.location.identity}_{FORECASTS}_hourly"
        self._attr_device_info = device_info(location)
        self._notify_task = None

    @property
    def coordinator(self):
        return self.location.coordinator(FORECASTS)

    async def async_added_to_hass(self):
        await WeatherEntity.async_added_to_hass(self)
        self._last_forecast = self._forecast_snapshot()
        self.async_on_remove(self.location.subscribe(self._changed))

    @property
    def available(self):
        return self.coordinator is not None

    @property
    def extra_state_attributes(self):
        return {
            **(self.coordinator.attributes if self.coordinator else {}),
            **self.location.attributes(FORECASTS),
            **self._condition()[1],
        }


class PlaceWeather(LocationForecast):
    """Present measured current weather and independent model forecasts."""

    _attr_name = None
    _attr_attribution = f"{ATTRIBUTION} The condition comes from a forecast."

    def _sample(self, field):
        if c := self.location.coordinator(OBSERVATIONS):
            state = c.states[field]
            if state.status(c.now(), c.monotonic()) in {"current", "retained"}:
                return state.sample
        return None

    def _value(self, field):
        return sample.value if (sample := self._sample(field)) else None

    @property
    def available(self):
        return any(
            self.location.coordinator(product) is not None
            for product in (OBSERVATIONS, FORECASTS)
            if product in self.location.products
        )

    @property
    def supported_features(self) -> WeatherEntityFeature:
        if self.location.fixed and not self.location.station_listed(FORECASTS):
            return WeatherEntityFeature(0)
        return WeatherEntityFeature.FORECAST_HOURLY

    @property
    def native_temperature(self):
        return self._value("temperature")

    @property
    def native_dew_point(self):
        return self._value("dew_point")

    @property
    def humidity(self):
        return self._value("humidity")

    @property
    def native_pressure(self):
        return self._value("sea_level_pressure")

    @property
    def native_wind_speed(self):
        return self._value("wind_speed")

    @property
    def native_wind_gust_speed(self):
        return self._value("wind_gust")

    @property
    def wind_bearing(self):
        return self._value("wind_direction")

    @property
    def extra_state_attributes(self):
        observation = self.location.attributes(OBSERVATIONS)
        forecast = self.location.attributes(FORECASTS)
        attrs = {
            "source_entity_id": self.location.source,
            **{
                f"{label}_station_{key}": item[f"station_{key}"]
                for label, item in (
                    ("observation", observation),
                    ("forecast", forecast),
                )
                for key in ("id", "name", "owner", "distance_km")
            },
            "observation_selection": observation["selection_reason"],
            "forecast_selection": forecast["selection_reason"],
            "observation_times": {
                field: sample.time.isoformat()
                for field in FIELDS
                if (sample := self._sample(field))
            },
        }
        if sample := self._sample("temperature"):
            attrs["observation_time"] = sample.time.isoformat()
        if c := self.location.coordinator(OBSERVATIONS):
            now, monotonic = c.now(), c.monotonic()
            attrs["observation_field_statuses"] = {
                field: state.status(now, monotonic) for field, state in c.states.items()
            }
            attrs["observation_last_successful_response"] = c.last_successful_response
            if c.cadence is not None:
                attrs["observation_reporting_interval_seconds"] = c.cadence.interval
        if c := self.coordinator:
            attrs["forecast_data_status"] = c.view.status
            attrs["forecast_last_successful_check"] = c.view.last_success_at
        if RAIN in self.location.products:
            attrs["hourly_precipitation_details"] = self.location.rain_attributes()
        attrs.update(self._condition()[1])
        return attrs


class PlaceProductSensor(SensorEntity):
    """Measured precipitation or the next forecast condition."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, location, product, *, current=False):
        self.location = location
        self.product = product
        self._current = current
        self._attr_unique_id = f"location_{self.location.identity}_{product}"
        self._attr_device_info = device_info(location)
        if product == RAIN:
            self._attr_translation_key = "hourly_precipitation"
            self._attr_device_class = SensorDeviceClass.PRECIPITATION
            self._attr_native_unit_of_measurement = UnitOfPrecipitationDepth.MILLIMETERS
            self._attr_suggested_unit_of_measurement = (
                UnitOfPrecipitationDepth.MILLIMETERS
            )
            self._attr_suggested_display_precision = 1
        else:
            if current:
                self._attr_unique_id += "_current_condition"
            self._attr_translation_key = (
                "current_forecast_condition" if current else "next_forecast_condition"
            )
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = sorted(set(FORECAST_CONDITIONS.values()))

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.location.subscribe(self.async_write_ha_state))

    @property
    def available(self):
        return self.location.coordinator(self.product) is not None

    @property
    def native_value(self):
        if self._current:
            return current_condition(self.location.coordinator(FORECASTS))[0]
        if c := self.location.coordinator(self.product):
            if self.product == FORECASTS:
                points = c.view.points
                return points[0].condition.value if points else None
            return c.state.sample.value
        return None

    @property
    def extra_state_attributes(self):
        attrs = self.location.attributes(self.product)
        if self.product == RAIN:
            return {**attrs, **self.location.rain_attributes()}
        if self._current:
            return {
                **attrs,
                **current_condition(self.location.coordinator(FORECASTS))[1],
            }
        if (c := self.location.coordinator(self.product)) and (points := c.view.points):
            point = points[0]
            attrs.update(
                forecast_time=point.time.isoformat(),
                source_icon=point.condition.raw,
                data_status=c.view.status,
            )
        return attrs
