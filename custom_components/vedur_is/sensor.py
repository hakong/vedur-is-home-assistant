"""Fixed-station measurements, each with its own timestamp and status sensors."""

from datetime import UTC, datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    EntityCategory,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo

from .api import BASE_URL
from .const import DOMAIN, WEATHER_GROUP_ID
from .temperature import FIELDS

ATTRIBUTION = (
    "Data provided by the Icelandic Met Office (vedur.is). Unofficial integration."
)
SOURCE = "official_aws_10min"
VALUE_TYPES = {
    "temperature": (SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS, 1),
    "dew_point": (SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS, 1),
    "humidity": (SensorDeviceClass.HUMIDITY, PERCENTAGE, 0),
    "wind_speed": (SensorDeviceClass.WIND_SPEED, UnitOfSpeed.METERS_PER_SECOND, 1),
    "wind_gust": (SensorDeviceClass.WIND_SPEED, UnitOfSpeed.METERS_PER_SECOND, 1),
    "wind_direction": (SensorDeviceClass.WIND_DIRECTION, DEGREE, 0),
    "sea_level_pressure": (
        SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        UnitOfPressure.HPA,
        1,
    ),
    "station_pressure": (SensorDeviceClass.ATMOSPHERIC_PRESSURE, UnitOfPressure.HPA, 1),
}
PERIODS = {
    "temperature": {"averaging_period_seconds": 60},
    "humidity": {"averaging_period_seconds": 60},
    "dew_point": {"averaging_period_seconds": 60},
    "wind_speed": {"averaging_period_seconds": 600},
    "wind_direction": {"averaging_period_seconds": 600},
    "wind_gust": {"averaging_period_seconds": 3, "maximum_period_seconds": 600},
    "sea_level_pressure": {
        "averaging_period_seconds": None,
        "pressure_reference": "sea_level",
    },
    "station_pressure": {
        "averaging_period_seconds": 60,
        "pressure_reference": "station_level",
    },
}
STATUSES = [
    "current",
    "retained",
    "missing",
    "stale",
    "error",
    "waiting",
    "quality_rejected",
]


def quality_attributes(state):
    """Keep rejected source evidence distinct from a usable measurement."""
    evidence = state.rejected or state.sample
    return {
        "rejected_value": state.rejected.raw_value if state.rejected else None,
        "rejected_time": state.rejected.time.isoformat() if state.rejected else None,
        "quality_flags": list(evidence.quality_flags) if evidence else [],
        **(dict(evidence.source_context) if evidence else {}),
    }


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(WEATHER_GROUP_ID) == 1:
        entry.runtime_data.add_platform(
            lambda runtime: _add_location_sensors(runtime, async_add_entities)
        )
        return
    if entry.data.get("rain") == 1:
        from .rain_sensor import RainSensor

        async_add_entities([RainSensor(entry), RainSensor(entry, diagnostic=True)])
        return
    if entry.data.get("place") == 1 or entry.data.get("location_pilot") == 1:
        _add_location_sensors(entry.runtime_data, async_add_entities)
        return
    if entry.data.get("forecast_pilot") == 1:
        from .forecast_sensor import ForecastStatus

        async_add_entities([ForecastStatus(entry)])
        return
    if entry.data.get("cap_pilot") == 1:
        from .cap_location import LOCAL_SENSOR_ID, alert_targets
        from .cap_sensor import CapSensor, LocalCapSensor

        entities = [
            CapSensor(entry, kind)
            for kind in ("active", "upcoming", "feed_status", "last_success")
        ]
        targets = alert_targets(entry.options)
        fixes = entry.runtime_data.history.fixes
        for source in fixes.keys() - targets.keys():
            del fixes[source]
        entities.extend(
            LocalCapSensor(entry, source, unique_id)
            for source, unique_id in targets.items()
        )
        registry = er.async_get(hass)
        kept = set(targets.values())
        for record in er.async_entries_for_config_entry(registry, entry.entry_id):
            uid = record.unique_id
            if uid not in kept and (
                uid == LOCAL_SENSOR_ID or uid.startswith(f"{LOCAL_SENSOR_ID}_")
            ):
                registry.async_remove(record.entity_id)
        async_add_entities(entities)
        return
    async_add_entities(
        [
            ObservationSensor(entry, field, kind)
            for field in FIELDS
            for kind in ("value", "observation_time", "data_status")
        ]
    )


def _add_location_sensors(runtime, async_add_entities):
    from .location import FORECASTS, OBSERVATIONS
    from .location_entity import LocationObservation, LocationStatus, PlaceProductSensor

    added = set()
    subentry_id = runtime.subentry.subentry_id if runtime.subentry else None
    legacy = runtime.settings.data.get("legacy") is True
    if legacy:
        async_add_entities(
            [PlaceProductSensor(runtime, FORECASTS, current=True)],
            config_subentry_id=subentry_id,
        )
    if runtime.fixed:
        registry = er.async_get(runtime.hass)
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"location_{runtime.identity}_official_synop"
        )
        if (
            entity_id
            and registry.async_get(entity_id).config_entry_id == runtime.entry.entry_id
        ):
            registry.async_remove(entity_id)

    @callback
    def add_products():
        for product in runtime.products:
            if product in added or (
                runtime.fixed
                and not runtime.station_listed(product)
                and not (legacy and product == OBSERVATIONS)
            ):
                continue
            added.add(product)
            if product == OBSERVATIONS:
                entities = [
                    *(LocationObservation(runtime, field) for field in FIELDS),
                    LocationStatus(runtime, product),
                ]
            elif product == FORECASTS:
                entities = [LocationStatus(runtime, product)]
                if runtime.discovered:
                    entities.append(PlaceProductSensor(runtime, product))
            else:
                entities = [PlaceProductSensor(runtime, product)]
            async_add_entities(entities, config_subentry_id=subentry_id)

    add_products()
    if runtime.fixed:
        runtime.subscribe(add_products)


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
        station_id = self._station["station"]
        self._attr_unique_id = f"pilot_{station_id}_{SOURCE}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"pilot_{station_id}")},
            name=self._station["name"],
            model=f"Automatic weather station {station_id}",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"{BASE_URL}/stations/{station_id}",
        )
        if kind == "value":
            device_class, unit, precision = VALUE_TYPES[field]
            self._attr_device_class = device_class
            self._attr_native_unit_of_measurement = unit
            self._attr_suggested_unit_of_measurement = unit
            self._attr_suggested_display_precision = precision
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
        if self.kind == "observation_time":
            return {}
        sample = self.measurement.sample
        lineage = {
            "station_id": self._station["station"],
            "station_owner": self._station.get("owner"),
            "source_product": SOURCE,
            "source_field": FIELDS[self.field],
            "native_unit_of_measurement": VALUE_TYPES[self.field][1],
            **PERIODS[self.field],
            "observation_time": sample.time.isoformat() if sample else None,
            "expires_at": datetime.fromtimestamp(sample.expires_at, UTC).isoformat()
            if sample
            else None,
            "latest_result": self.measurement.latest_result,
        }
        if self.kind == "value":
            return {
                **lineage,
                "data_status": self.data_status,
                "quality_flags": list(sample.quality_flags) if sample else [],
                **(dict(sample.source_context) if sample else {}),
                "timestamp_ahead_seconds": sample.timestamp_ahead_seconds
                if sample
                else None,
            }
        return {
            **lineage,
            **quality_attributes(self.measurement),
            "last_attempt": self.coordinator.last_attempt,
            "last_successful_response": self.coordinator.last_successful_response,
            "latitude": self._station.get("lat"),
            "longitude": self._station.get("lon"),
            "elevation_m": self._station.get("ele"),
        }
