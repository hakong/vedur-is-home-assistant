"""Bounded active-index fetch with cached, identity-checked full CAP messages."""

import asyncio
from collections import OrderedDict
from urllib.parse import quote

from .api import ApiError
from .cap import InvalidCap, identity, parse_message

BASE_URL = "https://api.vedur.is/cap"
MAX_MESSAGES = 128


class CapApi:
    def __init__(self, http):
        self.http = http
        self.cache = OrderedDict()

    async def _json(self, path, *, index=False):
        payload, retry = await self.http.request_json(
            BASE_URL + path, empty_on_204=index
        )
        if isinstance(payload, dict) and "status" in payload:
            raise ApiError("provider_error", retry)
        return payload, retry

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
