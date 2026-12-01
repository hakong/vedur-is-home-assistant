"""Bounded observation requests, without retries or source filling."""

import asyncio
import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic

import aiohttp

from .const import WEBSITE_URL
from .location import Coordinates
from .rain import parse_precipitation
from .synop import CLOUDLESS, clear_sky_in_daylight, parse_present_weather
from .temperature import InvalidResponse, Reading, numeric, parse_observations

BASE_URL = "https://api.vedur.is/weather"
RAIN_URL = f"{WEBSITE_URL}/api/observations/detailsByHour/"
MAX_BODY = 2 * 1024 * 1024
REQUEST_TIMEOUT = 20
CATALOGUE_TTL = 86400
CATALOGUE_RETRY = 60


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


async def request_json(session, url, params):
    try:
        async with session.get(
            url,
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
                return json.loads(body), retry
            except (ValueError, UnicodeError, RecursionError) as err:
                raise ApiError("invalid_json", retry) from err
    except TimeoutError as err:
        raise ApiError("timeout") from err
    except aiohttp.ClientError as err:
        raise ApiError("connection_error") from err


class OfficialApi:
    def __init__(self, session):
        self.session = session
        self._catalogue_lock = asyncio.Lock()
        self._catalogue_rows = {}
        self.station_names = {}
        self.station_owners = {}
        self._catalogue_due = 0
        self._catalogue_error = None
        self._catalogue_clock = monotonic

    async def _json(self, path, params=None):
        payload, retry = await request_json(self.session, BASE_URL + path, params)
        if isinstance(payload, dict) and "status" in payload:
            raise ApiError("provider_error", retry)
        return payload

    async def observations(self, station_id):
        payload = await self._json(
            "/observations/aws/10min/latest",
            {"station_id": station_id, "parameters": "basic"},
        )
        try:
            return parse_observations(payload, station_id)
        except InvalidResponse as err:
            raise ApiError(str(err)) from err

    async def catalogue(self):
        """Share active station coordinates across entries, never across IDs."""
        async with self._catalogue_lock:
            remaining = self._catalogue_due - self._catalogue_clock()
            if remaining > 0:
                if self._catalogue_error is not None:
                    raise ApiError(self._catalogue_error, remaining)
                return self._catalogue_rows

            try:
                payload = await self._json("/stations", {"active": "true"})
                rows = catalogue_coordinates(payload)
            except ApiError as err:
                self._catalogue_error = err.reason
                self._catalogue_due = self._catalogue_clock() + max(
                    CATALOGUE_RETRY, err.retry_after
                )
                raise

            self._catalogue_rows = rows
            self.station_names = {
                (row["type"], row["station"]): row["name"].strip()
                for row in payload
                if (row.get("type"), row["station"]) in rows
                and isinstance(row.get("name"), str)
                and row["name"].strip()
            }
            self.station_owners = {
                row["station"]: row["owner"].strip()
                for row in payload
                if (row.get("type"), row["station"]) in rows
                and isinstance(row.get("owner"), str)
                and row["owner"].strip()
            }
            self._catalogue_error = None
            self._catalogue_due = self._catalogue_clock() + CATALOGUE_TTL
            return rows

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
            reading = parse_present_weather(payload, station_id)
        except InvalidResponse as err:
            raise ApiError(str(err)) from err
        if reading.value == CLOUDLESS:
            position = (await self.catalogue()).get(("sk", station_id))
            if position is None:
                raise ApiError("missing_station_coordinates")
            reading = clear_sky_in_daylight(reading, position)
        return {"condition": reading}


def catalogue_coordinates(payload):
    if not isinstance(payload, list) or not payload:
        raise ApiError("invalid_station_catalogue")
    coordinates, seen = {}, set()
    for row in payload:
        sid = row.get("station") if isinstance(row, dict) else None
        if type(sid) is not int or sid <= 0 or sid in seen:
            raise ApiError("invalid_station_catalogue")
        seen.add(sid)
        kind = row.get("type")
        if kind not in ("sk", "sj"):
            continue
        try:
            coordinates[kind, sid] = Coordinates(row.get("lat"), row.get("lon"))
        except ValueError:
            continue
    if not coordinates:
        raise ApiError("empty_station_coordinates")
    return coordinates


class RainApi:
    def __init__(self, session):
        self.session = session

    async def precipitation(self, station_id, end):
        payload, retry = await request_json(
            self.session,
            RAIN_URL,
            {
                "stationId": station_id,
                "hour": end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S"),
            },
        )
        if isinstance(payload, dict) and "status" in payload:
            if (
                payload["status"] == 404
                and payload.get("detail") == "No observations found for station"
            ):
                if retry:
                    raise ApiError("provider_missing", retry)
                return Reading(end, None, "omitted")
            raise ApiError("provider_error", retry)
        try:
            return parse_precipitation(payload, end)
        except InvalidResponse as err:
            raise ApiError(str(err), retry) from err
