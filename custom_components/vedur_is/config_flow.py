"""Minimal setup flow for an isolated research HA instance."""

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import ApiError, OfficialApi
from .const import DOMAIN


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Explicit opt-in to the single-station pilot, not general station support."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(
            step_id="user", menu_options=["temperature", "alerts"]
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
        if any(
            entry.data.get("research_pilot") or entry.data.get("research_scaffold")
            for entry in self._async_current_entries()
        ):
            return self.async_abort(reason="single_instance_allowed")
        await self.async_set_unique_id("temperature_pilot_1474")
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            cache = self.hass.data.setdefault(DOMAIN, {}).setdefault("metadata", {})
            now = self.hass.loop.time()
            try:
                if now < cache.get("retry_at", 0):
                    raise ApiError("metadata_backoff")
                if now < cache.get("expires_at", 0):
                    station = cache["station"]
                else:
                    station = await OfficialApi(
                        async_get_clientsession(self.hass)
                    ).station(1474)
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
                    title=f"Temperature pilot: {station['name']}",
                    data={"research_pilot": 1, "station": station},
                )
        return self.async_show_form(step_id="temperature", errors=errors)
