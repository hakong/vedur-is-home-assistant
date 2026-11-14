"""Fixed-station measurements, each with its own timestamp and status sensors."""

from datetime import UTC, datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN
from .temperature import FIELDS

ATTRIBUTION = (
    "Data provided by the Icelandic Met Office (vedur.is). Unofficial integration."
)
SOURCE = "official_aws_10min"
STATUSES = [
    "current",
    "retained",
    "missing",
    "stale",
    "error",
    "waiting",
    "quality_rejected",
]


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
            ObservationSensor(entry, field, kind)
            for field in FIELDS
            for kind in ("value", "observation_time", "data_status")
        ]
    )


class ObservationSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION

    def __init__(self, entry, field, kind):
        self.coordinator = entry.runtime_data
        self.field = field
        self.measurement = self.coordinator.states[field]
        self.kind = kind
        self._station = entry.data["station"]
        # Preserve the first pilot's temperature registry identities.
        key = (
            field
            if kind == "value"
            else (kind if field == "temperature" else f"{field}_{kind}")
        )
        self._attr_translation_key = key
        self._attr_unique_id = f"pilot_1474_{SOURCE}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "pilot_1474")},
            name=self._station["name"],
            model="Automatic weather station 1474",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.vedur.is/vedur/athuganir/kort/#station=1474",
        )
        if kind == "value":
            humidity = field == "humidity"
            self._attr_device_class = (
                SensorDeviceClass.HUMIDITY
                if humidity
                else SensorDeviceClass.TEMPERATURE
            )
            unit = PERCENTAGE if humidity else UnitOfTemperature.CELSIUS
            self._attr_native_unit_of_measurement = unit
            self._attr_suggested_unit_of_measurement = unit
            self._attr_suggested_display_precision = 0 if humidity else 1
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
    def data_status(self):
        return self.measurement.status(
            self.coordinator.now(), self.coordinator.monotonic()
        )

    @property
    def available(self):
        return self.kind != "value" or self.data_status in {
            "current",
            "retained",
            "missing",
            "quality_rejected",
        }

    @property
    def native_value(self):
        sample = self.measurement.sample
        if self.kind == "data_status":
            return self.data_status
        if self.kind == "observation_time":
            return sample.time if sample else None
        if sample and self.data_status in {"current", "retained"}:
            return sample.value
        return None

    @property
    def extra_state_attributes(self):
        sample = self.measurement.sample
        if self.kind == "value":
            return {
                "station_id": 1474,
                "source_product": SOURCE,
                "source_field": FIELDS[self.field],
                "averaging_period_seconds": 60,
                "observation_time": sample.time.isoformat() if sample else None,
                "expires_at": datetime.fromtimestamp(sample.expires_at, UTC).isoformat()
                if sample
                else None,
                "data_status": self.data_status,
                "quality_flags": list(sample.quality_flags) if sample else [],
                "timestamp_ahead_seconds": sample.timestamp_ahead_seconds
                if sample
                else None,
            }
        if self.kind == "data_status":
            return {
                "latest_result": self.measurement.latest_result,
                "rejected_value": self.measurement.rejected.raw_value
                if self.measurement.rejected
                else None,
                "rejected_time": self.measurement.rejected.time.isoformat()
                if self.measurement.rejected
                else None,
                "quality_flags": list(self.measurement.rejected.quality_flags)
                if self.measurement.rejected
                else (list(sample.quality_flags) if sample else []),
                "last_attempt": self.coordinator.last_attempt,
                "last_successful_response": self.coordinator.last_successful_response,
                "station_id": 1474,
                "station_owner": self._station.get("owner"),
                "latitude": self._station.get("lat"),
                "longitude": self._station.get("lon"),
                "elevation_m": self._station.get("ele"),
            }
        return {}
