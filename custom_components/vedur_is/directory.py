"""Provider inventories identify candidates, never guarantee a measurement."""

import asyncio
from time import monotonic

from .api import CATALOGUE_RETRY, CATALOGUE_TTL, ApiError, request_json
from .const import WEBSITE_URL
from .location import FORECASTS, OBSERVATIONS, Candidate, Coordinates, distance_km
from .rain import RAIN
from .synop import SYNOP

MAP_URL = f"{WEBSITE_URL}/api/map"
BOUNDS = {"x1": -25, "x2": -12, "y1": 62, "y2": 68, "zoom": 18}
SAME_SITE_KM = 0.1
FIXED_PRODUCTS = (OBSERVATIONS, FORECASTS, RAIN, SYNOP)


def same_site(first, second):
    return (
        first.name.casefold() == second.name.casefold()
        and distance_km(first.location, second.location) <= SAME_SITE_KM
    )


def fixed_sites(rows):
    """Show one choice for same-name, co-located provider records."""
    anchors, products = {}, {}
    for product, items in rows.items():
        for item in items:
            anchors.setdefault(item.station_id, item)
            products.setdefault(item.station_id, set()).add(product)
    by_name = {}
    for item in anchors.values():
        by_name.setdefault(item.name.casefold(), []).append(item)
    for sid, item in anchors.items():
        nearby = [
            other.station_id
            for other in by_name[item.name.casefold()]
            if other.station_id != sid and same_site(item, other)
        ]
        if (
            len(nearby) == 1
            and nearby[0] < sid
            and products[sid].isdisjoint(products[nearby[0]])
        ):
            continue
        yield sid, item


def matching_site(anchor, items):
    exact = next((item for item in items if item.station_id == anchor.station_id), None)
    if exact is not None:
        return exact
    matches = [item for item in items if same_site(anchor, item)]
    return matches[0] if len(matches) == 1 else None


def fixed_products(rows, station_id):
    anchor = next(
        (
            item
            for items in rows.values()
            for item in items
            if item.station_id == station_id
        ),
        None,
    )
    if anchor is None:
        return {product: [] for product in rows}
    return {
        product: [site] if (site := matching_site(anchor, items)) else []
        for product, items in rows.items()
    }


def encode_fixed_products(rows):
    return {
        product: [
            site.station_id,
            site.name,
            site.location.latitude,
            site.location.longitude,
        ]
        for product, items in rows.items()
        if items
        for site in items[:1]
    }


def decode_fixed_products(data):
    """Read saved lookup metadata, not saved weather values."""
    if not isinstance(data, dict) or not data or data.keys() - set(FIXED_PRODUCTS):
        raise ValueError("Invalid product catalogue")
    result = {product: [] for product in FIXED_PRODUCTS}
    for product, row in data.items():
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("Invalid saved station")
        sid, name, lat, lon = row
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid saved station name")
        result[product] = [
            Candidate(sid, product, name, Coordinates(lat, lon), True, False)
        ]
    return result


def website_locations(payload, kind):
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ApiError("invalid_map_catalogue")
    rows = payload.get("features")
    if not isinstance(rows, list):
        raise ApiError("invalid_map_catalogue")
    locations, conflicts = {}, set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        properties, geometry = row.get("properties"), row.get("geometry")
        if not isinstance(properties, dict) or not isinstance(geometry, dict):
            continue
        station, point = properties.get("station"), geometry.get("coordinates")
        if (
            not isinstance(properties.get(kind), dict)
            or not isinstance(station, dict)
            or (kind == "observation" and station.get("isVirtual") is True)
            or geometry.get("type") != "Point"
            or not isinstance(point, list)
            or len(point) != 2
        ):
            continue
        sid, name = station.get("id"), station.get("name")
        if (
            type(sid) is not int
            or sid <= 0
            or not isinstance(name, str)
            or not name.strip()
        ):
            continue
        try:
            item = name.strip(), Coordinates(point[1], point[0])
        except ValueError:
            continue
        if sid in locations and locations[sid] != item:
            conflicts.add(sid)
        locations[sid] = item
    locations = {sid: item for sid, item in locations.items() if sid not in conflicts}
    if not locations:
        raise ApiError("empty_map_catalogue")
    return locations


class StationDirectory:
    def __init__(self, official_api):
        self._official_api = official_api
        self._map = {}
        self._locks = {kind: asyncio.Lock() for kind in ("forecast", "observation")}
        self._clock = monotonic

    async def _website(self, kind):
        async with self._locks[kind]:
            deadline, locations, error = self._map.get(kind, (0, {}, None))
            remaining = deadline - self._clock()
            if remaining > 0:
                if error:
                    raise ApiError(error, remaining)
                return locations
            try:
                body, _ = await request_json(
                    self._official_api.session, f"{MAP_URL}/{kind}/boundary/", BOUNDS
                )
                locations = website_locations(body, kind)
            except ApiError as err:
                self._map[kind] = (
                    self._clock() + max(CATALOGUE_RETRY, err.retry_after),
                    {},
                    err.reason,
                )
                raise
            self._map[kind] = self._clock() + CATALOGUE_TTL, locations, None
            return locations

    async def forecast_sites(self):
        return [
            Candidate(sid, FORECASTS, name, coords, True, False)
            for sid, (name, coords) in (await self._website("forecast")).items()
        ]

    async def discover(self, *, fixed=False, include_rain=False):
        """Load each inventory independently so one outage need not block setup."""
        results = await asyncio.gather(
            self._official_api.catalogue(),
            self._website("forecast"),
            *([self._website("observation")] if fixed or include_rain else []),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, ApiError):
                raise result
        official, forecast, *rain = (
            {} if isinstance(result, ApiError) else result for result in results
        )
        failed = set()
        if isinstance(results[0], ApiError):
            failed.update((OBSERVATIONS, SYNOP))
        if isinstance(results[1], ApiError):
            failed.add(FORECASTS)
        if rain and isinstance(results[2], ApiError):
            failed.add(RAIN)
        names = self._official_api.station_names
        rows = {
            OBSERVATIONS: {
                sid: (names.get((kind, sid), str(sid)), coords)
                for (kind, sid), coords in official.items()
                if kind == "sj"
            },
            FORECASTS: forecast,
        }
        if fixed:
            rows.update(
                {
                    SYNOP: {
                        sid: (names.get((kind, sid), str(sid)), coords)
                        for (kind, sid), coords in official.items()
                        if kind == "sk"
                    },
                }
            )
        if rain:
            rows[RAIN] = rain[0]
        return {
            product: [
                Candidate(
                    sid,
                    product,
                    name,
                    position,
                    True,
                    False,
                    self._official_api.station_owners.get(sid),
                )
                for sid, (name, position) in items.items()
            ]
            for product, items in rows.items()
        }, failed
