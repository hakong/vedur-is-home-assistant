"""Offline source/geometry comparisons, not an integration selection policy."""

import argparse
import csv
import json
import math
from pathlib import Path

from .temperature_inventory import PRODUCTS, counts


def coordinates(latitude, longitude):
    """Reject invalid locations rather than turning them into a real map point."""
    if (
        any(
            type(v) not in (int, float) or not math.isfinite(v)
            for v in (latitude, longitude)
        )
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        raise ValueError("Invalid coordinates")
    return latitude, longitude


def distance_km(a, b):
    lat1, lon1 = coordinates(*a)
    lat2, lon2 = coordinates(*b)
    h = (
        math.sin(math.radians(lat2 - lat1) / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def catalogues(metadata):
    """Use final first-seen catalogue versions; membership is not validation."""
    sources = []
    official = metadata["metadata_/stations?active=true"][-1]
    sources.append(
        (
            "official_10min",
            official["request"],
            [
                {
                    "id": str(s["station"]),
                    "name": s["name"],
                    "latitude": s["lat"],
                    "longitude": s["lon"],
                    "elevation_m": s.get("ele"),
                }
                for s in official["payload"]
                if s["type"] == "sj"
            ],
        )
    )
    for kind, product in (
        ("observation", "gott_latest"),
        ("forecast", "gott_chart_nextDays"),
    ):
        source = metadata["gott_map_" + kind][-1]
        stations = []
        for feature in source["payload"]["features"]:
            if feature["geometry"]["type"] != "Point":
                raise ValueError("Expected Point geometry")
            longitude, latitude = feature["geometry"]["coordinates"]
            station = feature["properties"]["station"]
            stations.append(
                {
                    "id": str(station["id"]),
                    "name": station["name"],
                    "latitude": latitude,
                    "longitude": longitude,
                    "elevation_m": None,
                }
            )
        sources.append((product, source["request"], stations))
    for _, _, stations in sources:
        if len({s["id"] for s in stations}) != len(stations):
            raise ValueError("Duplicate ID within a source catalogue")
        for station in stations:
            coordinates(station["latitude"], station["longitude"])
    return sources


def location_rows(metadata, fields, locations):
    seen = {}
    for profile in fields:
        if profile["field"] in {"t", "temperature"}:
            seen[(profile["product"], profile["station"])] = bool(
                profile.get("numeric", {}).get("n", 0)
            )
    rows = []
    for location in locations:
        point = coordinates(location["latitude"], location["longitude"])
        for product, request, stations in catalogues(metadata):
            ordered = sorted(
                (
                    (distance_km(point, (s["latitude"], s["longitude"])), s)
                    for s in stations
                ),
                key=lambda pair: (pair[0], pair[1]["id"]),
            )
            for rank, (distance, station) in enumerate(ordered[:2], 1):
                evidence = seen.get((product, station["id"]))
                rows.append(
                    {
                        "location": location["name"],
                        "latitude": point[0],
                        "longitude": point[1],
                        "product": product,
                        "rank": rank,
                        "station_id": station["id"],
                        "station_name": station["name"],
                        "distance_km": round(distance, 3),
                        "station_elevation_m": station["elevation_m"],
                        "series_temperature_evidence": (
                            "numeric_seen"
                            if evidence
                            else "no_numeric_seen"
                            if evidence is False
                            else "not_established"
                        ),
                        "catalogue_request": request,
                    }
                )
    return rows


def sensitivity_rows(audit):
    rows = []
    for profile in audit["temperature_profiles"]:
        if profile["product"] not in PRODUCTS:
            continue
        outcome = counts(profile)
        for limit, numeric in profile["numeric_polls_within_age_minutes"].items():
            if (
                type(numeric) is not int
                or not 0 <= numeric <= outcome["numeric_temperature"]
            ):
                raise ValueError("Age-qualified count exceeds numeric observations")
            rows.append(
                {
                    "product": profile["product"],
                    "station_id": profile["station"],
                    "age_limit_minutes": int(limit),
                    "attempts": outcome["attempts"],
                    "numeric_polls_within_limit": numeric,
                    "fraction_of_attempts": round(numeric / outcome["attempts"], 4)
                    if outcome["attempts"]
                    else None,
                    "cutoff_utc": audit["cutoff_utc"],
                }
            )
    return rows


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--locations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audit = json.loads(args.audit.read_text())
    manifest = json.loads((args.profiles / "manifest.json").read_text())
    if (
        audit["last_request"] != manifest["max_request_id"]
        or audit["cutoff_utc"] != manifest["cutoff_utc"]
    ):
        raise ValueError("Audit and profiles must refer to the same snapshot")
    args.output.mkdir(parents=True, exist_ok=True)
    write_csv(
        args.output / "location-study.csv",
        location_rows(
            json.loads((args.profiles / "metadata.json").read_text()),
            json.loads((args.profiles / "fields.json").read_text()),
            json.loads(args.locations.read_text()),
        ),
    )
    write_csv(args.output / "source-age-sensitivity.csv", sensitivity_rows(audit))


if __name__ == "__main__":
    main()
