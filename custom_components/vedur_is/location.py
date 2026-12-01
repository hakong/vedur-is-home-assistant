"""Conservative location policy, independent of HA entities and network requests."""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from .rain import RAIN
from .synop import SYNOP
from .temperature import numeric

OBSERVATIONS = "official_aws_10min"
FORECASTS = "gottvedur_highchart"
# Policy limits, not meteorological accuracy guarantees. No terrain correction.
LIMIT_KM = {OBSERVATIONS: 10.0, FORECASTS: 25.0, RAIN: 0.0, SYNOP: 0.0}
MAX_FALLBACK_EXTRA_KM = 2.0


@dataclass(frozen=True)
class Coordinates:
    latitude: float
    longitude: float

    def __post_init__(self):
        if not (
            numeric(self.latitude)
            and numeric(self.longitude)
            and -90 <= self.latitude <= 90
            and -180 <= self.longitude <= 180
        ):
            raise ValueError("invalid_coordinates")


def coordinates(attributes):
    """Missing/invalid is not (0, 0); accept standard numeric attributes only."""
    if not isinstance(attributes, dict):
        return None
    try:
        return Coordinates(attributes.get("latitude"), attributes.get("longitude"))
    except ValueError:
        return None


def resolve_location(state, attributes, zones=None):
    """Direct coordinates, or optional unambiguous person-zone fallback.

    Pass zones only for people. Trackers use standard coordinates exclusively.
    Zone input is {entity_id: attributes}; home callers resolve zone.home directly.
    """
    if not isinstance(state, str) or state in {"unknown", "unavailable", ""}:
        return None
    if not isinstance(attributes, dict):
        return None
    # A partially supplied/invalid coordinate pair must not become a zone guess.
    if "latitude" in attributes or "longitude" in attributes:
        return coordinates(attributes)
    if not zones or state == "not_home":
        return None
    if state == "home":
        return coordinates(zones.get("zone.home"))
    if state.startswith("zone."):
        return coordinates(zones.get(state))
    matches = [
        attrs
        for entity_id, attrs in zones.items()
        if entity_id.startswith("zone.")
        and isinstance(attrs, dict)
        and attrs.get("friendly_name") == state
    ]
    return coordinates(matches[0]) if len(matches) == 1 else None


def distance_km(first, second):
    lat1, lat2 = radians(first.latitude), radians(second.latitude)
    dlat = lat2 - lat1
    dlon = radians(second.longitude - first.longitude)
    chord = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(min(1.0, max(0.0, chord))))


@dataclass(frozen=True)
class Candidate:
    station_id: int
    product: str
    name: str
    location: Coordinates
    reviewed: bool
    usable: bool
    owner: str | None = None

    def __post_init__(self):
        if (
            type(self.station_id) is not int
            or self.station_id <= 0
            or self.product not in LIMIT_KM
            or not isinstance(self.location, Coordinates)
        ):
            raise ValueError("invalid_candidate")
        if type(self.reviewed) is not bool or type(self.usable) is not bool:
            raise ValueError("invalid_candidate_status")


@dataclass(frozen=True)
class Selection:
    product: str
    station: Candidate | None
    distance_km: float | None
    reason: str
    nearest_station_id: int | None = None
    nearest_distance_km: float | None = None

    @property
    def request_key(self):
        return (self.product, self.station.station_id) if self.station else None


def select_station(
    location, candidates, product, *, override=None, limit=None, preferred=()
):
    """Choose one whole product/station, never fill individual missing fields.

    Caller supplies reviewed capability and current model availability, not mere
    catalogue membership. The runtime must recheck freshness at presentation.
    """
    if product not in LIMIT_KM:
        raise ValueError("unknown_product")
    if limit is None:
        limit = LIMIT_KM[product]
    if location is None:
        return Selection(product, None, None, "invalid_location")
    indexed = {}
    for candidate in candidates:
        if candidate.product != product or not candidate.reviewed:
            continue
        if (
            candidate.station_id in indexed
            and candidate != indexed[candidate.station_id]
        ):
            return Selection(product, None, None, "conflicting_catalogue")
        indexed[candidate.station_id] = candidate
    ranked = sorted(
        (distance_km(location, c.location), c.station_id, c) for c in indexed.values()
    )
    nearest_id, nearest_distance = (
        (ranked[0][1], ranked[0][0]) if ranked else (None, None)
    )

    def result(candidate=None, distance=None, reason="no_reviewed_candidate"):
        return Selection(
            product, candidate, distance, reason, nearest_id, nearest_distance
        )

    if override is not None:
        if type(override) is not int or override not in indexed:
            return result(reason="invalid_override")
        chosen = indexed[override]
        distance = distance_km(location, chosen.location)
        if distance > limit:
            return result(reason="override_out_of_range")
        return (
            result(chosen, distance, "override")
            if chosen.usable
            else result(reason="override_unavailable")
        )
    if not ranked:
        return result()
    if nearest_distance > limit:
        return result(reason="out_of_range")
    fallback = None
    for distance, sid, candidate in ranked:
        if distance > limit or distance - nearest_distance > MAX_FALLBACK_EXTRA_KM:
            break
        if candidate.usable:
            choice = result(
                candidate,
                distance,
                "nearest" if candidate.station_id == nearest_id else "nearby_fallback",
            )
            if not preferred or sid in preferred:
                return choice
            if fallback is None:
                fallback = choice
    return fallback or result(reason="no_usable_nearby_candidate")


class LocationBinding:
    """Reject a previous location's completion, including move-away-and-back races."""

    def __init__(self, product):
        if product not in LIMIT_KM:
            raise ValueError("unknown_product")
        self.product = product
        self.location = self.selection = None
        self.generation = 0

    def update(self, location, selection):
        if selection.product != self.product or (
            location is None and selection.station is not None
        ):
            raise ValueError("invalid_binding")
        if (location, selection) != (self.location, self.selection):
            self.generation += 1
            self.location, self.selection = location, selection
        return self.generation

    def accepts(self, generation, product, station_id):
        return (
            self.location is not None
            and self.selection is not None
            and self.selection.station is not None
            and generation == self.generation
            and product == self.product
            and station_id == self.selection.station.station_id
        )
