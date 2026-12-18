"""Provider inventories identify candidates, never guarantee a measurement."""

import asyncio
from dataclasses import replace
from time import monotonic, time

from .api import CATALOGUE_RETRY, CATALOGUE_TTL, ApiError, request_json
from .cadence import MAX_INTERVAL_SECONDS, STEP_SECONDS
from .const import WEBSITE_URL
from .location import FORECASTS, OBSERVATIONS, Candidate, Coordinates, distance_km
from .rain import RAIN
from .temperature import FUTURE_TOLERANCE_SECONDS, parse_observations

SYNOP = "official_synop"  # Ignore retired entries in saved product lists.
MAP_URL = f"{WEBSITE_URL}/api/map"
BOUNDS = {"x1": -25, "x2": -12, "y1": 62, "y2": 68, "zoom": 18}
SAME_SITE_KM = 0.1
FIXED_PRODUCTS = (OBSERVATIONS, FORECASTS, RAIN)


def capability_label(products, failed=()):
    labels = []
    for product, label in ((OBSERVATIONS, "Observations"), (FORECASTS, "Forecast")):
        if products[product]:
            labels.append(label)
        elif product in failed:
            labels.append(f"{label} list unavailable")
    if len(labels) == 1 and not failed:
        return labels[0] + " only"
    return " + ".join(labels)


def observation_hints(payload, now):
    """Summarize usable fields in recent reports, not permanent capabilities."""
    if not isinstance(payload, list):
        return {}
    result = {}
    for row in payload:
        sid = row.get("station") if isinstance(row, dict) else None
        if type(sid) is not int:
            continue
        if sid in result:
            result[sid] = "Report unclear"
            continue
        fields = parse_observations([row], sid)
        stamp = fields["temperature"].time
        if (
            not stamp
            or not -FUTURE_TOLERANCE_SECONDS
            <= now - stamp.timestamp()
            < MAX_INTERVAL_SECONDS + STEP_SECONDS
        ):
            result[sid] = "No recent report"
            continue
        labels = [
            label
            for key, label in (
                ("temperature", "Temp"),
                ("wind_speed", "Wind"),
                ("wind_gust", "Gust"),
                ("humidity", "Humidity"),
                ("sea_level_pressure", "Pressure"),
            )
            if fields[key].result == "value"
        ]
        result[sid] = f"{stamp:%H:%M}: " + (", ".join(labels) or "No main readings")
    return result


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
    if not isinstance(data, dict) or not data or data.keys() - {*FIXED_PRODUCTS, SYNOP}:
        raise ValueError("Invalid product catalogue")
    result = {product: [] for product in FIXED_PRODUCTS}
    for product, row in data.items():
        if product == SYNOP:
            # Older places may have saved a staffed condition lookup alongside AWS.
            continue
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("Invalid saved station")
        sid, name, lat, lon = row
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid saved station name")
        candidate = Candidate(sid, product, name, Coordinates(lat, lon), True, False)
        if product != RAIN:
            result[product] = [candidate]
    # Old entries may have saved a website route, not an AWS station ID.
    result[RAIN] = [replace(site, product=RAIN) for site in result[OBSERVATIONS]]
    return result


def website_locations(payload):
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
            not isinstance(properties.get("forecast"), dict)
            or not isinstance(station, dict)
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
        self._forecast_map = (0, {}, None)
        self._lock = asyncio.Lock()
        self._clock = monotonic
        self._overview_lock = asyncio.Lock()
        self._overview = (0, None)

    async def hints(self):
        """Optional setup-only lookup; do not block setup on a slow API."""
        async with self._overview_lock:
            deadline, hints = self._overview
            if self._clock() >= deadline:
                try:
                    async with asyncio.timeout(3):
                        payload = await self._official_api.observation_overview()
                    hints = observation_hints(payload, time()) or None
                    delay = STEP_SECONDS
                except (TimeoutError, ApiError) as err:
                    hints = None
                    delay = max(CATALOGUE_RETRY, getattr(err, "retry_after", 0))
                self._overview = self._clock() + delay, hints
            return hints

    async def _website_forecasts(self):
        async with self._lock:
            deadline, locations, error = self._forecast_map
            remaining = deadline - self._clock()
            if remaining > 0:
                if error:
                    raise ApiError(error, remaining)
                return locations
            try:
                body, _ = await request_json(
                    self._official_api.session, f"{MAP_URL}/forecast/boundary/", BOUNDS
                )
                locations = website_locations(body)
            except ApiError as err:
                self._forecast_map = (
                    self._clock() + max(CATALOGUE_RETRY, err.retry_after),
                    {},
                    err.reason,
                )
                raise
            self._forecast_map = self._clock() + CATALOGUE_TTL, locations, None
            return locations

    async def forecast_sites(self):
        return [
            Candidate(sid, FORECASTS, name, coords, True, False)
            for sid, (name, coords) in (await self._website_forecasts()).items()
        ]

    async def discover(self):
        """Load each inventory independently so one outage need not block setup."""
        results = await asyncio.gather(
            self._official_api.catalogue(),
            self._website_forecasts(),
            return_exceptions=True,
        )
        for result in results:
            if isinstance(result, BaseException) and not isinstance(result, ApiError):
                raise result
        official, forecast = (
            {} if isinstance(result, ApiError) else result for result in results
        )
        failed = set()
        if isinstance(results[0], ApiError):
            failed.update((OBSERVATIONS, RAIN))
        if isinstance(results[1], ApiError):
            failed.add(FORECASTS)
        names = self._official_api.station_names
        rows = {
            OBSERVATIONS: {
                sid: (names.get((kind, sid), str(sid)), coords)
                for (kind, sid), coords in official.items()
                if kind == "sj"
            },
            FORECASTS: forecast,
        }
        rows[RAIN] = rows[OBSERVATIONS]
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
