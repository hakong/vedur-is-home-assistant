"""Upgrade legacy weather configuration and keep equivalent registry records."""

import asyncio
from types import MappingProxyType

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigSubentry,
)
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .const import (
    CONF_ENABLE_DERIVED_FORECASTS,
    CONFIG_VERSION,
    DOMAIN,
    LOCATION_SUBENTRY,
    WEATHER_GROUP_ID,
)
from .location import FORECASTS, OBSERVATIONS, coordinates
from .location_runtime import OVERRIDES, valid_source
from .rain import RAIN

FIELDS = {
    "t": "temperature",
    "rh": "humidity",
    "td": "dew_point",
    "f": "wind_speed",
    "fg": "wind_gust",
    "d": "wind_direction",
    "p": "sea_level_pressure",
}
LEGACY_ALERT = f"{DOMAIN}_weather_alerts"
CAP_ID = "cap_pilot_iceland"
CAP_ACTIVE = "cap_iceland_active"


def _settings(entry):
    return {**entry.data, **entry.options}


def _legacy_weather_id(key):
    return f"{DOMAIN}_{key}" if key == "home_weather" else f"{DOMAIN}_{key}_weather"


def _sources(records):
    prefix = f"{DOMAIN}_"
    return {
        source
        for record in records
        if record.unique_id.startswith(prefix)
        and (source := record.unique_id.removeprefix(prefix).rsplit("_", 1)[0])
        and valid_source(source)
    }


def _locations(hass, entry, settings, records, devices):
    entries = hass.config_entries.async_entries(DOMAIN)
    registry = er.async_get(hass)
    known = {
        sub.unique_id
        for item in entries
        if item is not entry
        for sub in item.subentries.values()
    }
    old_sources = _sources(records)

    def owns_legacy_location(key):
        # Older entries could overlap. Let the actual registry owner migrate
        # shared records, even if a different entry is brought up first.
        for domain, unique_id in (
            ("weather", _legacy_weather_id(key)),
            ("sensor", f"{DOMAIN}_{key}_t"),
        ):
            if entity_id := registry.async_get_entity_id(domain, DOMAIN, unique_id):
                return registry.async_get(entity_id).config_entry_id == entry.entry_id
        return True

    if settings.get("enable_home_weather", True) and (
        entries[0] is entry or "home_weather" in devices
    ):
        old_sources.add("zone.home")
    if settings.get("enable_person_weather", True):
        first_people = next(
            (
                item
                for item in entries
                if "station_ids" in _settings(item)
                and _settings(item).get("enable_person_weather", True)
            ),
            None,
        )
        if first_people is entry:
            old_sources.update(hass.states.async_entity_ids("person"))
    if settings.get("enable_device_tracker_weather", True):
        old_sources.update(
            source
            for source in settings.get("device_tracker_entity_ids", [])
            if valid_source(source) and source.startswith("device_tracker.")
        )

    for source in sorted(old_sources):
        uid = f"location_pilot_{source}"
        if uid in known:
            continue
        domain = source.split(".", 1)[0]
        if domain in {"person", "device_tracker"} and not settings.get(
            f"enable_{domain}_weather", True
        ):
            continue
        if source == "zone.home":
            title = "Home"
            key = identifier = "home_weather"
        else:
            key, identifier = source, f"{domain}_weather:{source}"
            state = hass.states.get(source)
            device = devices.get(identifier)
            title = (
                state.name
                if state
                else device.name
                if device
                else source.split(".", 1)[1]
            )
        if not owns_legacy_location(key):
            continue
        yield (
            uid,
            key,
            identifier,
            source,
            title,
            {
                "place": 1,
                "legacy": True,
                "source_entity_id": source,
                **dict.fromkeys(OVERRIDES.values()),
            },
        )

    if not settings.get("enable_station_weather", True):
        return
    inventory = {
        item.get("station"): item
        for item in settings.get("stations", [])
        if isinstance(item, dict) and type(item.get("station")) is int
    }
    for sid in dict.fromkeys(int(value) for value in settings["station_ids"]):
        uid = f"place_station_{sid}"
        if uid in known or not owns_legacy_location(str(sid)):
            continue
        key = str(sid)
        station = inventory.get(sid, {})
        device = devices.get(key)
        title = (device.name if device else None) or station.get("name") or key
        data = {"place": 1, "station_id": sid, "legacy": True}
        # Seed only known observation instruments. The normal directory discovers
        # forecasts and never substitutes a different instrument for these readings.
        if station.get("type") == "sj" and (
            point := coordinates(
                {"latitude": station.get("lat"), "longitude": station.get("lon")}
            )
        ):
            product = [sid, title, point.latitude, point.longitude]
            data["products"] = {OBSERVATIONS: product, RAIN: product}
        yield uid, key, key, f"station_{sid}", title, data


async def _move_alert(hass, registry, record):
    manager = hass.config_entries
    cap = manager.async_entry_for_domain_unique_id(DOMAIN, CAP_ID)
    if registry.async_get_entity_id("sensor", DOMAIN, CAP_ACTIVE):
        # An opt-in rewrite already owns this sensor; don't replace its identity.
        registry.async_remove(record.entity_id)
        return
    if cap is None:
        cap = ConfigEntry(
            version=CONFIG_VERSION,
            minor_version=1,
            domain=DOMAIN,
            title="Iceland weather alerts",
            data={"cap_pilot": 1, "language": "en"},
            source="user",
            options={},
            unique_id=CAP_ID,
            discovery_keys={},
            subentries_data={},
            disabled_by=ConfigEntryDisabler.USER,
        )
        await manager.async_add(cap)
        registry.async_update_entity(
            record.entity_id, config_entry_id=cap.entry_id, new_unique_id=CAP_ACTIVE
        )
        await manager.async_set_disabled_by(cap.entry_id, None)
    else:
        registry.async_update_entity(
            record.entity_id, config_entry_id=cap.entry_id, new_unique_id=CAP_ACTIVE
        )
        if cap.disabled_by is None:
            await manager.async_reload(cap.entry_id)


async def upgrade_legacy_entry(hass, entry):
    shared = hass.data.setdefault(DOMAIN, {})
    async with shared.setdefault("legacy_migration_lock", asyncio.Lock()):
        await _upgrade(hass, entry)


async def _upgrade(hass, entry):
    settings = _settings(entry)
    if not isinstance(settings.get("station_ids"), (tuple, list)) or any(
        type(value) not in (str, int) or not str(value).isdecimal() or int(value) <= 0
        for value in settings["station_ids"]
    ):
        raise ConfigEntryError(
            "Invalid saved Vedur station IDs; configuration was not changed"
        )
    manager = hass.config_entries
    registry, device_registry = er.async_get(hass), dr.async_get(hass)
    records = {
        (record.domain, record.unique_id): record
        for record in er.async_entries_for_config_entry(registry, entry.entry_id)
        if record.platform == DOMAIN
    }
    devices = {
        key: device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        for domain, key in device.identifiers
        if domain == DOMAIN
    }
    locations = list(_locations(hass, entry, settings, records.values(), devices))
    planned = []
    for uid, key, identifier, identity, title, data in locations:
        stem = f"location_{identity}"
        mappings = {
            ("sensor", f"{DOMAIN}_{key}_{old}"): f"{stem}_{OBSERVATIONS}_{new}"
            for old, new in FIELDS.items()
        }
        mappings["sensor", f"{DOMAIN}_{key}_condition"] = (
            f"{stem}_{FORECASTS}_current_condition"
        )
        mappings["weather", _legacy_weather_id(key)] = f"{stem}_{FORECASTS}_hourly"
        for (domain, old), new in mappings.items():
            if (
                (record := records.get((domain, old)))
                and (existing := registry.async_get_entity_id(domain, DOMAIN, new))
                and existing != record.entity_id
            ):
                raise ConfigEntryError(
                    "An existing Vedur location already uses a migration target"
                )
        planned.append((uid, devices.get(identifier), title, data, stem, mappings))

    existing_subentries = {sub.unique_id: sub for sub in entry.subentries.values()}
    for uid, device, title, data, stem, mappings in planned:
        sub = existing_subentries.get(uid)
        if sub is None:
            sub = ConfigSubentry(
                subentry_type=LOCATION_SUBENTRY,
                title=title,
                unique_id=uid,
                data=MappingProxyType(data),
            )
            manager.async_add_subentry(entry, sub)
        for key, new in mappings.items():
            if record := records.pop(key, None):
                registry.async_update_entity(
                    record.entity_id,
                    config_subentry_id=sub.subentry_id,
                    new_unique_id=new,
                )
        # Moving a device detaches any entities still attached to its old
        # subentry. Move compatible entity records before changing the device.
        if device:
            device_registry.async_update_device(
                device.id,
                new_config_subentry_id=sub.subentry_id,
                new_identifiers={
                    item for item in device.identifiers if item[0] != DOMAIN
                }
                | {(DOMAIN, stem)},
            )
    if record := records.pop(("sensor", LEGACY_ALERT), None):
        await _move_alert(hass, registry, record)
    retired = [
        record
        for record in records.values()
        if record.unique_id.startswith(f"{DOMAIN}_")
    ]
    for record in retired:
        if registry.async_get(record.entity_id):
            registry.async_remove(record.entity_id)
    for key, device in devices.items():
        if not key.startswith("location_") and not er.async_entries_for_device(
            registry, device.id, include_disabled_entities=True
        ):
            still_registered = device_registry.async_get(device.id)
            if still_registered and (DOMAIN, key) in still_registered.identifiers:
                device_registry.async_remove_device(device.id)
    canonical = manager.async_entry_for_domain_unique_id(DOMAIN, WEATHER_GROUP_ID)
    manager.async_update_entry(
        entry,
        data={WEATHER_GROUP_ID: 1},
        options={CONF_ENABLE_DERIVED_FORECASTS: True}
        if settings.get(CONF_ENABLE_DERIVED_FORECASTS) is True
        else {},
        version=CONFIG_VERSION,
        unique_id=WEATHER_GROUP_ID
        if canonical in (None, entry)
        else f"{WEATHER_GROUP_ID}:{entry.entry_id}",
        title="Vedur.is Weather",
    )
    if retired:
        ir.async_create_issue(
            hass,
            DOMAIN,
            "legacy_features_retired",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="legacy_features_retired",
        )
