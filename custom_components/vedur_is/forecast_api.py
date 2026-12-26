"""Vedur chart and station forecasts, with separate request schedules."""

import asyncio
import logging
from dataclasses import dataclass, field
from time import monotonic

from .api import ApiError
from .const import WEBSITE_URL
from .forecast import InvalidForecast
from .forecast_summary import StationOutlook, parse_station_forecast

FORECAST_URL = f"{WEBSITE_URL}/api/forecasts/highChart/"
STATION_URL = f"{WEBSITE_URL}/api/forecasts/station/"
_LOGGER = logging.getLogger(__name__)


@dataclass
class _StationCache:
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    outlook: StationOutlook | None = None
    next_allowed: float = 0
    failures: int = 0


class ForecastApi:
    def __init__(self, http):
        self.http = http
        self._stations = {}
        self._clock = monotonic

    async def fetch(self, station_id):
        payload, retry = await self.http.request_json(
            FORECAST_URL, {"stationId": station_id}
        )
        if isinstance(payload, dict) and ("status" in payload or "error" in payload):
            raise ApiError("provider_error", retry)
        return payload

    async def station_outlook(self, station_id):
        """Fetch only on demand. Share both forecast types across all locations."""
        if station_id not in self._stations:
            self._stations[station_id] = _StationCache()
        cache = self._stations[station_id]
        async with cache.lock:
            if self._clock() < cache.next_allowed:
                return cache.outlook
            retry = 0
            try:
                payload, retry = await self.http.request_json(
                    STATION_URL, {"stationId": station_id}
                )
                outlook = parse_station_forecast(payload, station_id)
            except (ApiError, InvalidForecast) as err:
                cache.failures += 1
                cache.outlook = None
                delay = max(
                    min(cache.failures * 300, 900), getattr(err, "retry_after", retry)
                )
                _LOGGER.debug(
                    "Station %s forecast unavailable: %s; retry in at least %s s",
                    station_id, err, delay,
                )
            else:
                cache.failures = 0
                cache.outlook = outlook
                delay = 900
            cache.next_allowed = self._clock() + delay
            return cache.outlook
