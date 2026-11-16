"""Separate measured sensors and forecast-only weather for a moving location."""

from datetime import UTC, datetime

from homeassistant.components.sensor import SensorEntity
from homeassistant.components.weather import WeatherEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN
from .location import FORECASTS, OBSERVATIONS
from .sensor import ATTRIBUTION, PERIODS, VALUE_TYPES, quality_attributes
from .temperature import FIELDS
from .weather import StationForecast


def device_info(entry):
    return DeviceInfo(
        identifiers={(DOMAIN, f"location_{entry.data['source_entity_id']}")},
        name=entry.title,
        entry_type=DeviceEntryType.SERVICE,
        model="Location: observations and forecasts are separate products",
    )


class LocationObservation(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, entry, field):
        self.location = entry.runtime_data
        self.field = field
        self._attr_translation_key = field
        self._attr_unique_id = f"location_{self.location.source}_{OBSERVATIONS}_{field}"
        self._attr_device_info = device_info(entry)
        device_class, unit, precision = VALUE_TYPES[field]
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_suggested_unit_of_measurement = unit
        self._attr_suggested_display_precision = precision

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
                **PERIODS[self.field],
                **quality_attributes(state),
            )
        return attrs


class LocationStatus(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry, product):
        self.location, self.product = entry.runtime_data, product
        self._attr_name = (
            "Observation selection" if product == OBSERVATIONS else "Forecast selection"
        )
        self._attr_unique_id = f"location_{self.location.source}_{product}_selection"
        self._attr_device_info = device_info(entry)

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
            if sid == attrs["station_id"]:
                attrs["field_statuses"] = fields
        return attrs


class LocationForecast(StationForecast):
    def __init__(self, entry):
        self.entry = entry
        self.location = entry.runtime_data
        self._attr_unique_id = f"location_{self.location.source}_{FORECASTS}_hourly"
        self._attr_device_info = device_info(entry)
        self._notify_task = None

    @property
    def coordinator(self):
        return self.location.coordinator(FORECASTS)

    async def async_added_to_hass(self):
        await WeatherEntity.async_added_to_hass(self)
        self.async_on_remove(self.location.subscribe(self._changed))

    @property
    def available(self):
        return self.coordinator is not None

    @property
    def extra_state_attributes(self):
        return {
            **(self.coordinator.attributes if self.coordinator else {}),
            **self.location.attributes(FORECASTS),
        }
