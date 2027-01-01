"""Icelandic Met Office observations, forecasts and warnings."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.config_validation import config_entry_only_config_schema

from .api import OfficialApi, RainApi, VedurHttp
from .cap_api import CapApi
from .cap_coordinator import CapCoordinator, CapHistory
from .const import CONFIG_VERSION, DOMAIN, WEATHER_GROUP_ID
from .coordinator import RequestGate
from .forecast_api import ForecastApi
from .location import FORECASTS, OBSERVATIONS
from .location_runtime import LocationRuntime, validate_entry
from .rain import RAIN
from .station_runtime import StationRuntime
from .stations import (
    FIXED_FORECAST_STATIONS,
    PILOT_STATIONS,
    RAIN_STATIONS,
)

PLATFORMS = [Platform.SENSOR]
WEATHER_PLATFORMS = [Platform.WEATHER, Platform.SENSOR]
CONFIG_SCHEMA = config_entry_only_config_schema(DOMAIN)


async def async_setup(hass, config):
    from .services import async_setup_services

    async_setup_services(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.version != 1:
        return entry.version == CONFIG_VERSION
    if "station_ids" in entry.data or "station_ids" in entry.options:
        from .migration import upgrade_legacy_entry

        await upgrade_legacy_entry(hass, entry)
    else:
        # Existing rewrite entries already have the new shape.
        hass.config_entries.async_update_entry(entry, version=CONFIG_VERSION)
    return True


def _http(hass):
    shared = hass.data.setdefault(DOMAIN, {})
    if "http" not in shared:
        shared["http"] = VedurHttp(async_get_clientsession(hass))
    return shared["http"]


def station_runtime(hass):
    """Share requests across fixed stations and tracked locations."""
    shared = hass.data.setdefault(DOMAIN, {})
    if "station_runtime" not in shared:
        http = _http(hass)
        shared["station_runtime"] = StationRuntime(
            hass, OfficialApi(http), ForecastApi(http), RainApi(http)
        )
    return shared["station_runtime"]


async def _setup_station(hass, entry, product, station_id, platforms):
    lease = await station_runtime(hass).acquire(product, station_id)
    entry.runtime_data = lease.coordinator
    try:
        await hass.config_entries.async_forward_entry_setups(entry, platforms)
    except BaseException:
        await lease.release()
        raise
    hass.data[DOMAIN].setdefault("station_leases", {})[entry.entry_id] = lease
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up locations or a separately configured data feed."""
    if entry.data == {WEATHER_GROUP_ID: 1}:
        from .location_group import LocationGroup

        entry.runtime_data = group = LocationGroup(hass, entry, station_runtime(hass))
        try:
            await group.sync(hass, entry)
            entry.async_on_unload(entry.add_update_listener(group.sync))
            await hass.config_entries.async_forward_entry_setups(
                entry, WEATHER_PLATFORMS
            )
        except BaseException:
            await group.stop()
            raise
        return True
    if "place" in entry.data or "location_pilot" in entry.data:
        if not validate_entry(entry.data):
            raise ConfigEntryError("Invalid location settings")
        entry.runtime_data = runtime = LocationRuntime(
            hass, entry, station_runtime(hass)
        )
        try:
            await runtime.start()
            await hass.config_entries.async_forward_entry_setups(
                entry, [Platform.WEATHER, Platform.SENSOR]
            )
        except BaseException:
            await runtime.stop()
            raise
        return True
    if "rain" in entry.data:
        station_id = entry.data.get("station_id")
        if (
            set(entry.data) != {"rain", "station_id"}
            or type(entry.data["rain"]) is not int
            or entry.data["rain"] != 1
            or type(station_id) is not int
            or station_id not in RAIN_STATIONS
        ):
            raise ConfigEntryError("Invalid measured precipitation settings")
        # Older standalone entries stored the Reykjavik website route as their ID.
        instrument = 1470 if station_id == 1 else station_id
        return await _setup_station(hass, entry, RAIN, instrument, PLATFORMS)
    if "forecast_pilot" in entry.data:
        if (
            set(entry.data) != {"forecast_pilot", "station_id"}
            or type(entry.data["forecast_pilot"]) is not int
            or entry.data["forecast_pilot"] != 1
            or type(entry.data["station_id"]) is not int
            or entry.data["station_id"] not in FIXED_FORECAST_STATIONS
        ):
            raise ConfigEntryError("Invalid forecast settings")
        return await _setup_station(
            hass,
            entry,
            FORECASTS,
            entry.data["station_id"],
            [Platform.WEATHER, Platform.SENSOR],
        )
    if (
        set(entry.data) == {"cap_pilot", "language"}
        and entry.data["cap_pilot"] == 1
        and entry.data["language"] in {"en", "is"}
    ):
        shared = hass.data.setdefault(DOMAIN, {})
        gate = shared.setdefault("cap_request_gate", RequestGate())
        api = shared.get("cap_api")
        if api is None:
            api = shared["cap_api"] = CapApi(_http(hass))
        history = shared.get("cap_history")
        if history is None:
            history = shared["cap_history"] = CapHistory()
        entry.runtime_data = coordinator = CapCoordinator(
            hass, entry, api, gate, history
        )
        try:
            await coordinator.start()
            await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        except BaseException:
            await coordinator.stop()
            raise
        return True
    if (
        entry.data.get("research_pilot") != 1
        or not isinstance(entry.data.get("station"), dict)
        or type(entry.data["station"].get("station")) is not int
        or entry.data["station"]["station"] not in PILOT_STATIONS
        or set(entry.data) != {"research_pilot", "station"}
    ):
        raise ConfigEntryError(
            "Unsupported configuration. Check the integration documentation before changing this entry."
        )
    return await _setup_station(
        hass, entry, OBSERVATIONS, entry.data["station"]["station"], PLATFORMS
    )


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    history = hass.data.get(DOMAIN, {}).get("cap_history")
    if entry.data.get("cap_pilot") and history is not None:
        history.fixes.clear()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove listeners, expiry timers and pending network work."""
    if entry.data == {WEATHER_GROUP_ID: 1}:
        return await entry.runtime_data.unload(WEATHER_PLATFORMS)
    platforms = (
        [Platform.WEATHER, Platform.SENSOR]
        if entry.data.get("forecast_pilot") == 1
        or entry.data.get("location_pilot") == 1
        or entry.data.get("place") == 1
        else PLATFORMS
    )
    if await hass.config_entries.async_unload_platforms(entry, platforms):
        lease = (
            hass.data.get(DOMAIN, {})
            .get("station_leases", {})
            .pop(entry.entry_id, None)
        )
        if lease is not None:
            await lease.release()
        else:
            await entry.runtime_data.stop()
        return True
    return False
