"""Bounded vedur.is chart request, with no observation or XML fallback."""

import json
from datetime import UTC, datetime

import aiohttp

from .api import MAX_BODY, REQUEST_TIMEOUT, ApiError, retry_seconds
from .const import WEBSITE_URL

FORECAST_URL = f"{WEBSITE_URL}/api/forecasts/highChart/"


class ForecastApi:
    def __init__(self, session):
        self.session = session

    async def fetch(self, station_id):
        try:
            async with self.session.get(
                FORECAST_URL,
                params={"stationId": station_id},
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                allow_redirects=False,
            ) as response:
                retry = retry_seconds(
                    response.headers.get("Retry-After"), datetime.now(UTC).timestamp()
                )
                if response.status != 200:
                    raise ApiError(f"http_{response.status}", retry)
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > MAX_BODY:
                        raise ApiError("response_too_large", retry)
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeError, RecursionError) as err:
                    raise ApiError("invalid_json", retry) from err
                # Keep Retry-After even for an error concealed in HTTP 200.
                if isinstance(payload, dict) and (
                    "status" in payload or "error" in payload
                ):
                    raise ApiError("provider_error", retry)
                return payload
        except TimeoutError as err:
            raise ApiError("timeout") from err
        except aiohttp.ClientError as err:
            raise ApiError("connection_error") from err
