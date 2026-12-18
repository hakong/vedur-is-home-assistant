"""Match a location to CAP warning areas without treating missing geometry as safe."""

from itertools import pairwise
from math import isfinite

from .cap import COLORS, SEVERITIES, items
from .location import Coordinates, distance_km

ALERT_LOCATIONS = "alert_locations"
ALERT_PERSON = "alert_person"  # Preserve the original sensor for existing selections.
LOCAL_SENSOR_ID = "cap_iceland_local"
MAX_POSITION_AGE = 30 * 60


def alert_targets(options):
    """Return configured source IDs and stable local alert sensor IDs."""
    legacy = options.get(ALERT_PERSON)
    locations = options.get(ALERT_LOCATIONS, [legacy] if legacy else [])
    return {
        source: (
            LOCAL_SENSOR_ID if source == legacy else f"{LOCAL_SENSOR_ID}_{source}"
        )
        for source in locations
    }


def _union(results):
    unknown = False
    for result in results:
        if result is True:
            return True
        unknown |= result is None
    return None if unknown else False


def _point(value):
    return Coordinates(*map(float, value.split(",")))


def _polygon(position, value):
    try:
        ring = [_point(vertex) for vertex in value.split()]
    except (AttributeError, TypeError, ValueError):
        return None
    if len(ring) < 4 or ring[0] != ring[-1] or len(set(ring)) < 3:
        return None
    longitudes = [vertex.longitude for vertex in ring]
    if max(longitudes) - min(longitudes) > 180:
        return None  # This feed covers Iceland, not the antimeridian.

    x, y = position.longitude, position.latitude
    inside, boundary = False, False
    area = 0.0
    x0, y0 = longitudes[0], ring[0].latitude
    for a, b in pairwise(ring):
        ax, ay = a.longitude, a.latitude
        bx, by = b.longitude, b.latitude
        area += (ax - x0) * (by - y0) - (ay - y0) * (bx - x0)
        if (
            min(ax, bx) <= x <= max(ax, bx)
            and min(ay, by) <= y <= max(ay, by)
            and abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) <= 1e-10
        ):
            boundary = True
        if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
            inside = not inside
    return (inside or boundary) if abs(area) > 1e-12 else None


def _circle(position, value):
    try:
        center, radius = value.split()
        radius = float(radius)
        distance = distance_km(position, _point(center))
    except (AttributeError, TypeError, ValueError):
        return None
    return distance <= radius if isfinite(radius) and radius >= 0 else None


def _area(position, area):
    results = [
        test(position, value)
        for key, test in (("polygon", _polygon), ("circle", _circle))
        for value in items(area.get(key, []))
    ]
    if not results:
        return None  # Region names and geocodes alone are not boundaries.
    match = _union(results)
    if match is True and ("altitude" in area or "ceiling" in area):
        return None  # No verified altitude in feet above sea level.
    return match


def _rank(alert):
    color = alert.get("color")
    severity = alert.get("severity")
    severity = severity.casefold() if isinstance(severity, str) else ""
    return (COLORS.index(color) + 1 if color in COLORS else 0) * 10 + (
        SEVERITIES.index(severity) + 1 if severity in SEVERITIES else 0
    )


def local_alerts(alerts, position, references):
    """Return one entry per matching bulletin and flag unresolved coverage."""
    matches = {}
    unresolved = set()
    for phase in ("upcoming", "active"):
        for alert in alerts[phase]:
            key = (alert["sender"], alert["identifier"], alert["sent"])
            match = _union(_area(position, area) for area in alert["areas"])
            if match is None:
                unresolved.add(key)
            elif match:
                previous = matches.get(key)
                ranked = {
                    **{
                        field: value for field, value in alert.items() if field != "areas"
                    },
                    "area_names": [area["areaDesc"] for area in alert["areas"]],
                    "phase": phase,
                    "alert_id": list(key),
                    "replaces": references.get(key, []),
                    "warning_level": _rank(alert),
                }
                if (
                    previous is None
                    or ranked["warning_level"] >= previous["warning_level"]
                ):
                    matches[key] = ranked
    return [matches[key] for key in sorted(matches)], len(unresolved.difference(matches))
