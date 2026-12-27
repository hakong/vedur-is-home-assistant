"""Exercise the shared transport without sending requests to Vedur."""

import asyncio
import unittest
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from itertools import pairwise
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

try:
    from custom_components.vedur_is.api import ApiError, OfficialApi, RainApi, VedurHttp
    from custom_components.vedur_is.cap_api import CapApi
    from custom_components.vedur_is.forecast_api import ForecastApi
except ModuleNotFoundError as err:
    if err.name not in {"homeassistant", "aiohttp"}:
        raise
    HA_AVAILABLE = False
else:
    HA_AVAILABLE = True


class Session:
    def __init__(self):
        self.starts = []
        self.active = Counter()
        self.peak = Counter()
        self.replies = {}
        self.hold = {}
        self.clock = asyncio.get_running_loop().time

    @asynccontextmanager
    async def get(self, url, **_kwargs):
        host = urlsplit(url).hostname
        self.starts.append((host, self.clock()))
        self.active[host] += 1
        self.peak[host] = max(self.peak[host], self.active[host])
        try:
            if event := self.hold.get(url):
                await event.wait()
            await asyncio.sleep(0)
            status, headers = self.replies.get(url, (200, {}))

            async def chunks(_size):
                yield b"{}"

            yield SimpleNamespace(
                status=status,
                headers=headers,
                content=SimpleNamespace(iter_chunked=chunks),
            )
        finally:
            self.active[host] -= 1


@unittest.skipUnless(HA_AVAILABLE, "Run in the pinned HA container")
class HostPacingTests(unittest.IsolatedAsyncioTestCase):
    async def test_fifty_concurrent_requests_are_paced_and_bounded(self):
        session = Session()
        http = VedurHttp(session)
        now = 0.0
        session.clock = http._clock = lambda: now

        async def advance(delay):
            nonlocal now
            now += delay

        # Advance only transport waits. The fake session still yields to other tasks.
        with patch("custom_components.vedur_is.api.asyncio", wraps=asyncio) as transport:
            transport.sleep = advance
            requests = asyncio.gather(
                *(http.request_json("https://api.vedur.is/weather") for _ in range(50))
            )
            await http.request_json("https://www.vedur.is/api/forecast")
            self.assertFalse(requests.done())
            await requests
        starts = [stamp for host, stamp in session.starts if host == "api.vedur.is"]
        self.assertEqual(len(starts), 50)
        self.assertEqual(session.peak["api.vedur.is"], 3)
        for before, after in pairwise(starts):
            self.assertEqual(after - before, 0.5)

    async def test_observation_429_pauses_rain_and_cap_but_not_forecasts(self):
        session = Session()
        session.replies[
            "https://api.vedur.is/weather/observations/aws/10min/latest"
        ] = (
            429,
            {"Retry-After": "180"},
        )
        http = VedurHttp(session)
        now = asyncio.get_running_loop().time()
        http._clock = lambda: now
        with self.assertRaisesRegex(ApiError, "http_429") as raised:
            await OfficialApi(http).observations(1474)
        self.assertEqual(raised.exception.retry_after, 180)
        with self.assertRaisesRegex(ApiError, "host_rate_limited") as raised:
            await RainApi(http).precipitation(1474, datetime.now(UTC))
        self.assertAlmostEqual(raised.exception.retry_after, 180)
        with self.assertRaisesRegex(ApiError, "host_rate_limited"):
            await CapApi(http).snapshot()
        self.assertEqual(await ForecastApi(http).fetch(1474), {})
        self.assertEqual(
            [host for host, _ in session.starts], ["api.vedur.is", "www.vedur.is"]
        )
        now += 180
        self.assertEqual(
            (await http.request_json("https://api.vedur.is/weather"))[0], {}
        )

    async def test_429_while_queued_does_not_send_more_requests(self):
        session = Session()
        limited = "https://api.vedur.is/limited"
        release = session.hold[limited] = asyncio.Event()
        session.replies[limited] = (429, {})
        http = VedurHttp(session)
        with (
            patch("custom_components.vedur_is.api.HOST_MAX_IN_FLIGHT", 1),
            patch("custom_components.vedur_is.api.HOST_REQUEST_SPACING", 0),
        ):
            first = asyncio.create_task(http.request_json(limited))
            await asyncio.sleep(0)
            queued = asyncio.create_task(
                http.request_json("https://api.vedur.is/weather")
            )
            await asyncio.sleep(0)
            release.set()
            first_error, second_error = await asyncio.gather(
                first, queued, return_exceptions=True
            )
        self.assertEqual(first_error.reason, "http_429")
        self.assertEqual(first_error.retry_after, 60)
        self.assertEqual(second_error.reason, "host_rate_limited")
        self.assertEqual(len(session.starts), 1)

    async def test_cancellation_releases_the_in_flight_slot(self):
        session = Session()
        limited = "https://api.vedur.is/hold"
        session.hold[limited] = asyncio.Event()
        http = VedurHttp(session)
        with (
            patch("custom_components.vedur_is.api.HOST_MAX_IN_FLIGHT", 1),
            patch("custom_components.vedur_is.api.HOST_REQUEST_SPACING", 0),
        ):
            pending = asyncio.create_task(http.request_json(limited))
            await asyncio.sleep(0)
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            async with asyncio.timeout(1):
                await http.request_json("https://api.vedur.is/weather")
        self.assertEqual(len(session.starts), 2)
