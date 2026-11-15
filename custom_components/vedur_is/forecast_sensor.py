"""Explain missing forecasts even when HA suppresses unavailable weather attributes."""

from typing import ClassVar

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .forecast import SOURCE


class ForecastStatus(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Forecast data status"
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options: ClassVar[list[str]] = [
        "waiting",
        "error",
        "expired",
        "missing",
        "near_term_gap",
        "available",
        "retained",
    ]

    def __init__(self, entry):
        self.coordinator = entry.runtime_data
        sid = self.coordinator.station_id
        self._attr_unique_id = f"{sid}_{SOURCE}_status"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"forecast_{sid}")})

    async def async_added_to_hass(self):
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    @property
    def native_value(self):
        return self.coordinator.view.status

    @property
    def extra_state_attributes(self):
        return self.coordinator.attributes
