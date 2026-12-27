"""Bounded vedur.is chart request, with no observation or XML fallback."""

from .api import ApiError
from .const import WEBSITE_URL

FORECAST_URL = f"{WEBSITE_URL}/api/forecasts/highChart/"
DAILY_FORECAST_URL = f"{WEBSITE_URL}/api/forecasts/station/"


class ForecastApi:
    def __init__(self, http):
        self.http = http

    async def fetch(self, station_id):
        payload, retry = await self.http.request_json(
            FORECAST_URL, {"stationId": station_id}
        )
        if isinstance(payload, dict) and ("status" in payload or "error" in payload):
            raise ApiError("provider_error", retry)
        return payload


class DailyForecastApi(ForecastApi):
    """Separate, opt-in provider station summaries."""

    async def fetch(self, station_id):
        payload, retry = await self.http.request_json(
            DAILY_FORECAST_URL, {"stationId": station_id}
        )
        if isinstance(payload, dict) and ("status" in payload or "error" in payload):
            raise ApiError("provider_error", retry)
        return payload
