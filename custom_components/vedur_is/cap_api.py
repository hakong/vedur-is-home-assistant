"""Bounded active-index fetch with cached, identity-checked full CAP messages."""

import asyncio
import json
from collections import OrderedDict
from datetime import UTC, datetime
from urllib.parse import quote

import aiohttp

from .api import ApiError, retry_seconds
from .cap import InvalidCap, identity, parse_message

BASE_URL = "https://api.vedur.is/cap"
MAX_MESSAGES = 128
MAX_BODY = 2 * 1024 * 1024


class CapApi:
    def __init__(self, session):
        self.session = session
        self.cache = OrderedDict()

    async def _json(self, path, *, index=False):
        retry = 0
        try:
            async with self.session.get(
                BASE_URL + path,
                timeout=aiohttp.ClientTimeout(total=20),
                allow_redirects=False,
            ) as response:
                retry = retry_seconds(
                    response.headers.get("Retry-After"), datetime.now(UTC).timestamp()
                )
                if response.status == 204 and index:
                    return [], retry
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
                return payload, retry
        except TimeoutError as err:
            raise ApiError("timeout", retry) from err
        except aiohttp.ClientError as err:
            raise ApiError("connection_error", retry) from err

    async def snapshot(self):
        retry = 0
        try:
            async with asyncio.timeout(90):
                index, retry = await self._json(
                    "/capbroker/active/category/Met", index=True
                )
                if not isinstance(index, list) or len(index) > MAX_MESSAGES:
                    raise InvalidCap("invalid_index")
                refs = {identity(row): row for row in index}
                messages = []
                for key, row in refs.items():
                    now = asyncio.get_running_loop().time()
                    cached = self.cache.get(key)
                    if cached is not None and now < cached[0]:
                        message = cached[1]
                        self.cache.move_to_end(key)
                    else:
                        path = "/capbroker/sender/{}/identifier/{}/sent/{}/json".format(
                            *(
                                quote(row[field], safe="")
                                for field in ("sender", "identifier", "sent")
                            )
                        )
                        payload, retry = await self._json(path)
                        message = parse_message(payload, key)
                        self.cache[key] = (
                            asyncio.get_running_loop().time() + 3600,
                            message,
                        )
                        self.cache.move_to_end(key)
                        while len(self.cache) > MAX_MESSAGES:
                            self.cache.popitem(last=False)
                    messages.append(message)
                return tuple(messages)
        except InvalidCap as err:
            raise ApiError(str(err), retry) from err
        except TimeoutError as err:
            raise ApiError("snapshot_timeout", retry) from err
