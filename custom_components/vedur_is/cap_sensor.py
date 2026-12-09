"""Countrywide counts, original warning information and explicit feed health."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .cap import COLORS, SEVERITIES, highest_alert_value
from .const import DOMAIN, WEBSITE_URL


class CapSensor(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_attribution = (
        "Data provided by the Icelandic Met Office (vedur.is). Unofficial integration."
    )

    def __init__(self, entry, kind):
        self.coordinator = entry.runtime_data
        self.kind = kind
        self._attr_unique_id = f"cap_iceland_{kind}"
        self._attr_translation_key = f"cap_{kind}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "cap_iceland")},
            name="Iceland weather alerts",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"{WEBSITE_URL}/en/vidvaranir/",
        )
        self._attr_icon = "mdi:weather-cloudy-alert"
        if kind == "feed_status":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = ["current", "waiting", "error", "stale"]
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif kind == "last_success":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        if kind in {"feed_status", "last_success"}:
            self._attr_entity_registry_enabled_default = False

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    async def async_update(self):
        await self.coordinator.async_refresh()

    @property
    def available(self):
        return (
            self.kind in {"feed_status", "last_success"}
            or self.coordinator.status == "current"
        )

    @property
    def native_value(self):
        if self.kind == "feed_status":
            return self.coordinator.status
        if self.kind == "last_success":
            return self.coordinator.last_success
        # Language translations are not separate alerts; count distinct messages.
        return len(
            {
                (item["sender"], item["identifier"], item["sent"])
                for item in self.coordinator.alerts[self.kind]
            }
        )

    @property
    def extra_state_attributes(self):
        if self.kind in {"active", "upcoming"}:
            alerts = self.coordinator.alerts[self.kind]
            return {
                "coverage": "Iceland (not filtered to your location)",
                "source_product": "imo_cap_met",
                "data_status": self.coordinator.status,
                "last_successful_response": self.coordinator.last_success,
                "alerts": alerts,
                "alert_highest_color": highest_alert_value(alerts, "color", COLORS),
                "alert_highest_severity": highest_alert_value(
                    alerts, "severity", SEVERITIES
                ),
            }
        if self.kind == "feed_status":
            return {
                "last_error": self.coordinator.error,
                "last_attempt": self.coordinator.last_attempt,
            }
        return {}
