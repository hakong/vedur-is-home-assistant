"""Bounded observation requests, without retries or source filling."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic
from urllib.parse import urlsplit

import aiohttp

from .location import Coordinates
from .rain import parse_precipitation
from .temperature import InvalidResponse, numeric, parse_observations

BASE_URL = "https://api.vedur.is/weather"
RAIN_PATH = "/observations/aws/hour"
MAX_BODY = 2 * 1024 * 1024
REQUEST_TIMEOUT = 20
HOST_REQUEST_SPACING = 0.5
HOST_MAX_IN_FLIGHT = 3
HOST_DEFAULT_COOLDOWN = 60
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


@dataclass
class _HostBudget:
    in_flight: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(HOST_MAX_IN_FLIGHT)
    )
    start_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_start: float = 0.0
    blocked_until: float = 0.0

    def check_cooldown(self, now):
        if (remaining := self.blocked_until - now) > 0:
            raise ApiError("host_rate_limited", remaining)


class VedurHttp:
    """Share pacing and a 429 cooldown across all products on each host."""

    def __init__(self, session):
        self.session = session
        self._hosts = {}
        self._clock = monotonic

    async def request_json(self, url, params=None, *, empty_on_204=False):
        host = urlsplit(url).hostname
        budget = self._hosts.get(host)
        if budget is None:
            budget = self._hosts[host] = _HostBudget()
        budget.check_cooldown(self._clock())
        async with budget.in_flight:
            async with budget.start_lock:
                budget.check_cooldown(self._clock())
                if (delay := budget.next_start - self._clock()) > 0:
                    await asyncio.sleep(delay)
                # A request already in flight could have received a 429 while we slept.
                budget.check_cooldown(self._clock())
                budget.next_start = self._clock() + HOST_REQUEST_SPACING
            return await self._request(budget, url, params, empty_on_204)

    async def _request(self, budget, url, params, empty_on_204):
        retry = 0
        try:
            async with self.session.get(
                url,
                params=params,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
                allow_redirects=False,
            ) as response:
                retry = retry_seconds(
                    response.headers.get("Retry-After"), datetime.now(UTC).timestamp()
                )
                if response.status == 429:
                    retry = retry or HOST_DEFAULT_COOLDOWN
                    budget.blocked_until = max(
                        budget.blocked_until, self._clock() + retry
                    )
                if response.status == 204 and empty_on_204:
                    return [], retry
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
            raise ApiError("timeout", retry) from err
        except aiohttp.ClientError as err:
            raise ApiError("connection_error", retry) from err


class OfficialApi:
    def __init__(self, http):
        self.http = http
        self._catalogue_lock = asyncio.Lock()
        self._catalogue_rows = {}
        self.station_names = {}
        self.station_owners = {}
        self._catalogue_due = 0
        self._catalogue_error = None
        self._catalogue_clock = monotonic

    async def _json(self, path, params=None):
        payload, retry = await self.http.request_json(BASE_URL + path, params)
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

    async def observation_overview(self):
        """One national response for setup hints, never used as entity state."""
        return await self._json(
            "/observations/aws/10min/latest", {"parameters": "basic"}
        )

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
                row["station"]: row["owner"].strip(" ,")
                for row in payload
                if (row.get("type"), row["station"]) in rows
                and isinstance(row.get("owner"), str)
                and row["owner"].strip(" ,")
            }
            self._catalogue_error = None
            self._catalogue_due = self._catalogue_clock() + CATALOGUE_TTL
            return rows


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
    def __init__(self, http):
        self.http = http

    async def precipitation(self, station_id, end):
        # Latest may already point to the following, incomplete hour.
        day = end.astimezone(UTC).date().isoformat()
        payload, retry = await self.http.request_json(
            BASE_URL + RAIN_PATH,
            {
                "station_id": station_id,
                "parameters": "basic",
                "day_from": day,
                "day_to": day,
            },
        )
        if isinstance(payload, dict) and "status" in payload:
            raise ApiError("provider_error", retry)
        try:
            return parse_precipitation(payload, station_id, end)
        except InvalidResponse as err:
            raise ApiError(str(err), retry) from err
