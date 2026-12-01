"""Explicit map searches against Iceland's public IS 50V place-name points."""

from collections import OrderedDict
from time import monotonic

from .api import ApiError, request_json
from .location import Coordinates

GAZETTEER_URL = "https://gis.lmi.is/geoserver/IS_50V/ows"


class PlaceSearch:
    def __init__(self, session):
        self.session = session
        self.cache = OrderedDict()
        self.retry_at = 0

    async def search(self, query):
        clean = " ".join(query.split())
        # CQL single-quoted literals escape a quote by doubling it. Wildcards
        # are limited to our prefix match rather than taken from the input.
        if not 2 <= len(clean) <= 80 or any(c in clean for c in "%_\\"):
            return []
        key = clean.casefold()
        now = monotonic()
        if (cached := self.cache.get(key)) and now < cached[0]:
            self.cache.move_to_end(key)
            return cached[1]
        if now < self.retry_at:
            raise ApiError("search_backoff")
        escaped = clean.replace("'", "''")
        try:
            payload, _ = await request_json(
                self.session,
                GAZETTEER_URL,
                {
                    "service": "WFS",
                    "version": "2.0.0",
                    "request": "GetFeature",
                    "typeNames": "IS_50V:v_ornefni_klasi",
                    "count": 20,
                    "outputFormat": "application/json",
                    "srsName": "CRS:84",
                    "propertyName": "ornefni,nafnberi,geom",
                    "CQL_FILTER": f"ornefni ILIKE '{escaped}%'",
                },
            )
            if not isinstance(payload, dict) or not isinstance(
                payload.get("features"), list
            ):
                raise ApiError("invalid_gazetteer_response")
        except ApiError as err:
            self.retry_at = monotonic() + max(30, err.retry_after)
            raise

        results = []
        for feature in payload["features"]:
            if not isinstance(feature, dict):
                continue
            props, geo = feature.get("properties"), feature.get("geometry")
            if (
                not isinstance(props, dict)
                or not isinstance(geo, dict)
                or geo.get("type") != "Point"
            ):
                continue
            name, kind = props.get("ornefni"), props.get("nafnberi")
            point = geo.get("coordinates")
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(point, list)
                or len(point) < 2
            ):
                continue
            try:
                position = Coordinates(point[1], point[0])
            except ValueError:
                continue
            label = f"{name} ({kind})" if isinstance(kind, str) and kind else name
            result = (label, position)
            if result not in results:
                results.append(result)
        results.sort(
            key=lambda result: (
                result[0].split(" (", 1)[0].casefold() != key,
                result[0].casefold(),
            )
        )
        self.cache[key] = (monotonic() + 3600, results)
        self.cache.move_to_end(key)
        while len(self.cache) > 64:
            self.cache.popitem(last=False)
        return results
