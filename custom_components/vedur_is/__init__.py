"""Isolated fixed-station pilot; never reinterpret legacy production entries."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import OfficialApi
from .cap_api import CapApi
from .cap_coordinator import CapCoordinator
from .const import DOMAIN
from .coordinator import RequestGate, TemperatureCoordinator
from .forecast_api import ForecastApi
from .forecast_coordinator import ForecastCoordinator
from .stations import FORECAST_STATIONS, PILOT_STATIONS

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Accept only explicit research entries; never reinterpret production data."""
    if entry.data == {"research_scaffold": True}:
        return True
    if "forecast_pilot" in entry.data:
        if (
            set(entry.data) != {"forecast_pilot", "station_id"}
            or type(entry.data["forecast_pilot"]) is not int
            or entry.data["forecast_pilot"] != 1
            or type(entry.data["station_id"]) is not int
            or entry.data["station_id"] not in FORECAST_STATIONS
        ):
            raise ConfigEntryError("Invalid forecast pilot entry")
        gate = (
            hass.data.setdefault(DOMAIN, {})
            .setdefault("forecast_gates", {})
            .setdefault(entry.data["station_id"], RequestGate())
        )
        entry.runtime_data = coordinator = ForecastCoordinator(
            hass, entry, ForecastApi(async_get_clientsession(hass)), gate
        )
        try:
            await coordinator.start()
            await hass.config_entries.async_forward_entry_setups(
                entry, [Platform.WEATHER, Platform.SENSOR]
            )
        except BaseException:
            await coordinator.stop()
            raise
        return True
    if (
        set(entry.data) == {"cap_pilot", "language"}
        and entry.data["cap_pilot"] == 1
        and entry.data["language"] in {"en", "is"}
    ):
        shared = hass.data.setdefault(DOMAIN, {})
        gate = shared.setdefault("cap_request_gate", RequestGate())
        api = shared.get("cap_api")
        if api is None:
            api = shared["cap_api"] = CapApi(async_get_clientsession(hass))
        entry.runtime_data = coordinator = CapCoordinator(hass, entry, api, gate)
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
        raise ConfigEntryError("This research branch cannot load production entries")
    gate = (
        hass.data.setdefault(DOMAIN, {})
        .setdefault("request_gates", {})
        .setdefault(entry.data["station"]["station"], RequestGate())
    )
    entry.runtime_data = coordinator = TemperatureCoordinator(
        hass, entry, OfficialApi(async_get_clientsession(hass)), gate
    )
    try:
        await coordinator.start()
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await coordinator.stop()
        raise
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove listeners, expiry timers and pending network work."""
    if entry.data == {"research_scaffold": True}:
        return True
    platforms = (
        [Platform.WEATHER, Platform.SENSOR]
        if entry.data.get("forecast_pilot") == 1
        else PLATFORMS
    )
    if await hass.config_entries.async_unload_platforms(entry, platforms):
        await entry.runtime_data.stop()
        return True
    return False
