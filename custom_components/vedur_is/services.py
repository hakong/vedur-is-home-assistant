"""One-off forecast lookup; no device or configuration entry is created."""

import voluptuous as vol
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from . import station_runtime
from .api import ApiError
from .const import DOMAIN
from .forecast import forecast_rows
from .location import FORECASTS, Coordinates, distance_km


@callback
def async_setup_services(hass):
    async def get_forecast(call):
        try:
            position = Coordinates(call.data["latitude"], call.data["longitude"])
        except ValueError as err:
            raise ServiceValidationError("Invalid latitude or longitude.") from err
        pool = station_runtime(hass)
        try:
            candidates = await pool.directory.forecast_sites()
        except ApiError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="forecast_directory_unavailable",
            ) from err
        site = min(
            candidates,
            key=lambda c: (distance_km(position, c.location), c.station_id),
        )
        lease = await pool.acquire(FORECASTS, site.station_id)
        try:
            view = lease.coordinator.view
            if view.status not in {"available", "retained"}:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="forecast_unavailable",
                    translation_placeholders={"station": site.name},
                )
            return {
                "forecast_station": {
                    "station_id": site.station_id,
                    "name": site.name,
                    "distance_km": round(distance_km(position, site.location), 2),
                },
                "forecast_status": view.status,
                "units": {
                    "temperature": "°C",
                    "dew_point": "°C",
                    "humidity": "%",
                    "pressure": "hPa",
                    "wind_speed": "m/s",
                    "wind_bearing": "°",
                    "precipitation": "mm",
                },
                "forecast": forecast_rows(view.points),
            }
        finally:
            await lease.release()

    hass.services.async_register(
        DOMAIN,
        "get_forecast_for_location",
        get_forecast,
        schema=vol.Schema(
            {
                vol.Required("latitude"): vol.All(
                    vol.Coerce(float), vol.Range(min=-90, max=90)
                ),
                vol.Required("longitude"): vol.All(
                    vol.Coerce(float), vol.Range(min=-180, max=180)
                ),
                vol.Optional("type", default="hourly"): vol.In(["hourly"]),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
