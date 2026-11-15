"""Minimal setup flow for an isolated research HA instance."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .api import ApiError, OfficialApi
from .const import DOMAIN
from .stations import FORECAST_STATIONS, PILOT_STATIONS


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Explicit opt-in to reviewed stations, not general station support."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(
            step_id="user", menu_options=["temperature", "forecast", "alerts"]
        )

    async def async_step_forecast(self, user_input=None):
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id")
            if not isinstance(selected, str) or selected not in {
                str(s) for s in FORECAST_STATIONS
            }:
                errors["station_id"] = "unsupported_station"
            else:
                await self.async_set_unique_id(f"forecast_pilot_{selected}")
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Forecast pilot: {FORECAST_STATIONS[int(selected)]}",
                    data={"forecast_pilot": 1, "station_id": int(selected)},
                )
        return self.async_show_form(
            step_id="forecast",
            data_schema=self._station_schema(stations=FORECAST_STATIONS),
            errors=errors,
        )

    async def async_step_alerts(self, user_input=None):
        await self.async_set_unique_id("cap_pilot_iceland")
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(
                title="Iceland weather alerts",
                data={"cap_pilot": 1, "language": user_input["language"]},
            )
        return self.async_show_form(
            step_id="alerts",
            data_schema=vol.Schema(
                {vol.Required("language", default="en"): vol.In(["en", "is"])}
            ),
        )

    async def async_step_temperature(self, user_input=None):
        errors = {}
        if user_input is not None:
            selected = user_input.get("station_id", "1474")
            if not isinstance(selected, str) or selected not in {
                str(station) for station in PILOT_STATIONS
            }:
                return self.async_show_form(
                    step_id="temperature",
                    data_schema=self._station_schema(),
                    errors={"station_id": "unsupported_station"},
                )
            station_id = int(selected)
            # Keep the original pilot identity; new stations cannot collide with it.
            await self.async_set_unique_id(
                "temperature_pilot_1474"
                if station_id == 1474
                else f"observation_pilot_{station_id}"
            )
            self._abort_if_unique_id_configured()
            cache = (
                self.hass.data.setdefault(DOMAIN, {})
                .setdefault("metadata", {})
                .setdefault(station_id, {})
            )
            now = self.hass.loop.time()
            try:
                if now < cache.get("retry_at", 0):
                    raise ApiError("metadata_backoff")
                if now < cache.get("expires_at", 0):
                    station = cache["station"]
                else:
                    station = await OfficialApi(
                        async_get_clientsession(self.hass)
                    ).station(station_id)
                    cache.update(
                        station=station, expires_at=self.hass.loop.time() + 86400
                    )
            except ApiError as err:
                if err.reason != "metadata_backoff":
                    cache["retry_at"] = self.hass.loop.time() + max(
                        300, err.retry_after
                    )
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Observation pilot: {station['name']}",
                    data={"research_pilot": 1, "station": station},
                )
        return self.async_show_form(
            step_id="temperature",
            data_schema=self._station_schema(
                user_input.get("station_id", "1474") if user_input else "1474"
            ),
            errors=errors,
        )

    @staticmethod
    def _station_schema(default="1474", stations=PILOT_STATIONS):
        return vol.Schema(
            {
                vol.Required("station_id", default=default): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": str(station), "label": label}
                            for station, label in stations.items()
                        ]
                    )
                ),
            }
        )
