"""An interval amount and status, with station and time on both entities."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory, UnitOfPrecipitationDepth
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, WEBSITE_URL
from .sensor import ATTRIBUTION
from .stations import RAIN_STATIONS

AVAILABLE = {"current", "retained"}


class RainSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, entry, *, diagnostic=False):
        self.coordinator = entry.runtime_data
        self.station_id = entry.data["station_id"]
        self.diagnostic = diagnostic
        key = "rain_status" if diagnostic else "hourly_precipitation"
        self._attr_translation_key = key
        self._attr_unique_id = f"rain_{self.station_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"rain_{self.station_id}")},
            name=RAIN_STATIONS[self.station_id],
            entry_type=DeviceEntryType.SERVICE,
            model="Measured hourly precipitation",
            configuration_url=f"{WEBSITE_URL}/en/vedur/athuganir/{self.station_id}/",
        )
        if diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = [
                "current",
                "retained",
                "missing",
                "stale",
                "error",
                "waiting",
            ]
        else:
            self._attr_device_class = SensorDeviceClass.PRECIPITATION
            self._attr_native_unit_of_measurement = UnitOfPrecipitationDepth.MILLIMETERS
            self._attr_suggested_unit_of_measurement = (
                UnitOfPrecipitationDepth.MILLIMETERS
            )
            self._attr_suggested_display_precision = 1

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    async def async_update(self):
        await self.coordinator.async_refresh()

    @property
    def available(self):
        return self.diagnostic or self.coordinator.status in AVAILABLE

    @property
    def native_value(self):
        status = self.coordinator.status
        if self.diagnostic:
            return status
        return self.coordinator.state.sample.value if status in AVAILABLE else None

    @property
    def extra_state_attributes(self):
        return {
            **self.coordinator.attributes,
            "source_field": "precipitation",
            "native_unit_of_measurement": UnitOfPrecipitationDepth.MILLIMETERS,
        }
