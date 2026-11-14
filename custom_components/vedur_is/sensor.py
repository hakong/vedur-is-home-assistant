"""Fixed-station pilot: one measured temperature and two explicit diagnostics."""

from datetime import UTC, datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN

ATTRIBUTION = (
    "Data provided by the Icelandic Met Office (vedur.is). Unofficial integration."
)
SOURCE = "official_aws_10min"
STATUSES = ["current", "retained", "missing", "stale", "error", "waiting"]


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get("cap_pilot") == 1:
        from .cap_sensor import CapSensor

        async_add_entities(
            [
                CapSensor(entry, kind)
                for kind in ("active", "upcoming", "feed_status", "last_success")
            ]
        )
        return
    async_add_entities(
        [
            TemperatureSensor(entry, kind)
            for kind in ("temperature", "observation_time", "data_status")
        ]
    )


class TemperatureSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, entry, kind):
        self.coordinator = entry.runtime_data
        self.kind = kind
        self._station = entry.data["station"]
        self._attr_translation_key = kind
        self._attr_unique_id = f"pilot_1474_{SOURCE}_{kind}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "pilot_1474")},
            name=self._station["name"],
            model="Automatic weather station 1474",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.vedur.is/vedur/athuganir/kort/#station=1474",
        )
        if kind == "temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_suggested_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_suggested_display_precision = 1
        else:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            if kind == "observation_time":
                self._attr_device_class = SensorDeviceClass.TIMESTAMP
            else:
                self._attr_device_class = SensorDeviceClass.ENUM
                self._attr_options = STATUSES

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    async def async_update(self):
        await self.coordinator.async_refresh()

    @property
    def available(self):
        return self.kind != "temperature" or self.coordinator.status in {
            "current",
            "retained",
            "missing",
        }

    @property
    def native_value(self):
        sample = self.coordinator.state.sample
        if self.kind == "data_status":
            return self.coordinator.status
        if self.kind == "observation_time":
            return sample.time if sample else None
        if sample and self.coordinator.status in {"current", "retained"}:
            return sample.value
        return None

    @property
    def extra_state_attributes(self):
        sample = self.coordinator.state.sample
        if self.kind == "temperature":
            return {
                "station_id": 1474,
                "source_product": SOURCE,
                "observation_time": sample.time.isoformat() if sample else None,
                "expires_at": datetime.fromtimestamp(sample.expires_at, UTC).isoformat()
                if sample
                else None,
                "data_status": self.coordinator.status,
                "timestamp_ahead_seconds": sample.timestamp_ahead_seconds
                if sample
                else None,
            }
        if self.kind == "data_status":
            return {
                "latest_result": self.coordinator.state.latest_result,
                "last_attempt": self.coordinator.last_attempt,
                "last_successful_response": self.coordinator.last_successful_response,
                "station_id": 1474,
                "station_owner": self._station.get("owner"),
                "latitude": self._station.get("lat"),
                "longitude": self._station.get("lon"),
                "elevation_m": self._station.get("ele"),
            }
        return {}
