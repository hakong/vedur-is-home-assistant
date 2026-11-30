"""Observed condition and its report diagnostics, separate from forecasts."""

from datetime import UTC, datetime

from astral import Observer
from astral.sun import elevation
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .const import DOMAIN, WEBSITE_URL
from .sensor import ATTRIBUTION, STATUSES, quality_attributes
from .stations import SYNOP_LOCATIONS, SYNOP_STATIONS
from .synop import CLOUDLESS, CONDITIONS, SYNOP

# Geometric center of the solar disk at standard apparent sunrise/sunset.
SUNRISE_ELEVATION_DEGREES = -0.833


class SynopSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_attribution = ATTRIBUTION
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, entry, *, diagnostic=False):
        self.coordinator = entry.runtime_data
        self.measurement = self.coordinator.state
        self.station_id = entry.data["station_id"]
        self.observer = Observer(*SYNOP_LOCATIONS[self.station_id])
        self.diagnostic = diagnostic
        name = "present_weather_status" if diagnostic else "present_weather"
        self._attr_translation_key = name
        self._attr_unique_id = f"synop_{self.station_id}_{name}"
        self._attr_options = (
            STATUSES
            if diagnostic
            else sorted({*CONDITIONS.values(), "sunny", "clear-night"})
        )
        if diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"synop_{self.station_id}")},
            name=SYNOP_STATIONS[self.station_id],
            entry_type=DeviceEntryType.SERVICE,
            model="SYNOP weather observations",
            configuration_url=f"{WEBSITE_URL}/en/vedur/athuganir/{self.station_id}/",
        )

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.subscribe(self.async_write_ha_state))

    @property
    def available(self):
        return self.diagnostic or self.coordinator.status in {
            "current",
            "retained",
            "missing",
            "quality_rejected",
        }

    @property
    def native_value(self):
        status = self.coordinator.status
        if self.diagnostic:
            return status
        if status in {"current", "retained"}:
            sample = self.measurement.sample
            if sample.value == CLOUDLESS:
                angle = elevation(self.observer, sample.time, with_refraction=False)
                return "sunny" if angle >= SUNRISE_ELEVATION_DEGREES else "clear-night"
            return CONDITIONS[sample.value]
        return None

    @property
    def extra_state_attributes(self):
        sample = self.measurement.sample
        latest = self.measurement.latest_time
        return {
            "station_id": self.station_id,
            "source_product": SYNOP,
            "source_field": "w",
            "data_status": self.coordinator.status,
            "latest_result": self.measurement.latest_result,
            "latest_report_time": latest.isoformat() if latest else None,
            "observation_time": sample.time.isoformat() if sample else None,
            "expires_at": datetime.fromtimestamp(sample.expires_at, UTC).isoformat()
            if sample
            else None,
            **quality_attributes(self.measurement),
        }
