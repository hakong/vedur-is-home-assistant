"""Countrywide counts, original warning information and explicit feed health."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.event import async_track_state_change_event

from .cap import COLORS, SEVERITIES, highest_alert_value
from .cap_location import LOCAL_SENSOR_ID, MAX_POSITION_AGE, local_alerts
from .const import DOMAIN, WEBSITE_URL
from .location import coordinates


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
        self.async_on_remove(self.coordinator.subscribe(self._write_state))

    @callback
    def _write_state(self):
        self.async_write_ha_state()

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


class LocalCapSensor(CapSensor):
    """Opt-in location filter over the existing national feed."""

    def __init__(self, entry, source, unique_id):
        super().__init__(entry, "local")
        self.source = source
        self._person = source.startswith("person.")
        self._attr_unique_id = unique_id
        if unique_id != LOCAL_SENSOR_ID:
            state = self.coordinator.hass.states.get(source)
            self._attr_translation_key = "cap_local_for"
            self._attr_translation_placeholders = {
                "location": state.name if state else source.split(".", 1)[1]
            }
        self._alerts = []
        self._unresolved = None
        self._location_status = "missing"

    def _position(self):
        state = self.hass.states.get(self.source)
        if not self._usable_state(state):
            return None, "missing"
        if not self._person:
            point = coordinates(dict(state.attributes))
            return point, "current" if point is not None else "missing"
        source = state.attributes.get("source")
        if isinstance(source, str) and source.startswith("device_tracker."):
            state = self.hass.states.get(source)
        if not self._usable_state(state):
            return None, "missing"
        position = coordinates(dict(state.attributes))
        if position is None:
            return None, "missing"
        # HA updates last_reported even for battery-only changes. Without a
        # dedicated GPS timestamp, only renewed location evidence restarts the clock.
        fix = (state.entity_id, position, state.attributes.get("gps_accuracy"))
        fixes = self.coordinator.history.fixes
        if self.source not in fixes or fixes[self.source][0] != fix:
            fixes[self.source] = (fix, state.last_updated.timestamp())
        age = self.coordinator.now() - fixes[self.source][1]
        if not -120 <= age <= MAX_POSITION_AGE:
            return None, "stale"
        return position, "current"

    @staticmethod
    def _usable_state(state):
        return (
            state is not None
            and state.state not in {"unknown", "unavailable"}
            and not state.attributes.get("restored")
        )

    @callback
    def _refresh_matches(self):
        self._alerts, self._unresolved = [], None
        position, self._location_status = self._position()
        if position is None or not self.available:
            return
        references = {
            self._alert_id(message.key): [
                list(self._alert_id(ref)) for ref in message.refs
            ]
            for message in self.coordinator.messages
            if message.refs
        }
        self._alerts, self._unresolved = local_alerts(
            self.coordinator.alerts, position, references
        )

    @staticmethod
    def _alert_id(key):
        sender, identifier, sent = key
        return sender, identifier, sent.isoformat()

    @callback
    def _write_state(self):
        self._refresh_matches()
        super()._write_state()

    @callback
    def _source_changed(self, _event):
        self._write_state()

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_state_change_event(self.hass, self.source, self._source_changed)
        )
        self._refresh_matches()

    @property
    def native_value(self):
        return len(self._alerts) if self._unresolved == 0 else None

    @property
    def extra_state_attributes(self):
        return {
            "location_entity_id": self.source,
            **({"person_entity_id": self.source} if self._person else {}),
            "location_status": self._location_status,
            "data_status": self.coordinator.status,
            "last_successful_response": self.coordinator.last_success,
            "unresolved_coverage_count": self._unresolved,
            "alerts": self._alerts,
            "alert_highest_color": highest_alert_value(self._alerts, "color", COLORS),
            "alert_highest_severity": highest_alert_value(
                self._alerts, "severity", SEVERITIES
            ),
        }
