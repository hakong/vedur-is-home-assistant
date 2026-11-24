"""Bounded requests to the official API, without retries or source filling."""

import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import aiohttp

from .synop import parse_present_weather
from .temperature import InvalidResponse, numeric, parse_observations

BASE_URL = "https://api.vedur.is/weather"
MAX_BODY = 2 * 1024 * 1024
REQUEST_TIMEOUT = 20


class ApiError(Exception):
    """Safe diagnostic category, not an upstream body or URL."""

    def __init__(self, reason, retry_after=0):
        super().__init__(reason)
        self.reason = reason
        self.retry_after = retry_after


def retry_seconds(value, now):
    if not value:
        return 0
    try:
        seconds = int(value)
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
            if stamp.tzinfo is None:
                return 0
            seconds = stamp.timestamp() - now
        except (ValueError, TypeError, OverflowError):
            return 0
    # Unrepresentably large headers are malformed, not usable timer deadlines.
    return max(0, seconds) if numeric(seconds) else 0


class OfficialApi:
    def __init__(self, session):
        self.session = session

    async def _json(self, path, params=None):
        try:
            async with self.session.get(
                BASE_URL + path,
                params=params,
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
                if isinstance(payload, dict) and "status" in payload:
                    raise ApiError("provider_error", retry)
                return payload
        except TimeoutError as err:
            raise ApiError("timeout") from err
        except aiohttp.ClientError as err:
            raise ApiError("connection_error") from err

    async def observations(self, station_id):
        payload = await self._json(
            "/observations/aws/10min/latest",
            {"station_id": station_id, "parameters": "basic"},
        )
        try:
            return parse_observations(payload, station_id)
        except InvalidResponse as err:
            raise ApiError(str(err)) from err

    async def station(self, station_id):
        row = await self._json(f"/stations/{station_id}")
        if (
            not isinstance(row, dict)
            or type(row.get("station")) is not int
            or row["station"] != station_id
            or row.get("type") != "sj"
            or not isinstance(row.get("name"), str)
            or not row["name"].strip()
            or not numeric(row.get("lat"))
            or not -90 <= row["lat"] <= 90
            or not numeric(row.get("lon"))
            or not -180 <= row["lon"] <= 180
        ):
            raise ApiError("invalid_station")
        return {
            key: row.get(key)
            for key in ("station", "name", "owner", "lat", "lon", "ele")
        }

    async def present_weather(self, station_id):
        payload = await self._json(
            "/observations/synop/latest", {"station_id": station_id}
        )
        try:
            return {"condition": parse_present_weather(payload, station_id)}
        except InvalidResponse as err:
            raise ApiError(str(err)) from err
